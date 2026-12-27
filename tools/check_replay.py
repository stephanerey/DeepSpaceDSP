"""Contrôle d'un WAV IQ en lecture seule. La sortie ne contient ni IQ ni spectres."""
from hashlib import sha256
from pathlib import Path
import argparse
import json
from dataclasses import asdict
import numpy as np
from scipy.signal import get_window

from deepspace.dsp import Config,Engine,FFT,Law
from deepspace.formats import iter_wav


def replay(path, cfg, block):
    engine=Engine(cfg)
    digest=sha256()
    t=[]
    rows=[]
    segments=0
    tail=np.empty(0,complex)
    direct=[]
    w=get_window(cfg.b.window,cfg.b.n)
    for f in iter_wav(path,block=block):
        digest.update(f.iq)
        _,b,z=engine.process(f)
        if engine.reason:
            raise ValueError(engine.reason)
        if z is not None:
            data=np.concatenate((tail,z.iq))
            used=len(data)//cfg.b.n*cfg.b.n
            direct.extend((np.abs(data[:used].reshape(-1,cfg.b.n)*w)**2).sum(axis=1)/np.dot(w,w))
            tail=data[used:].copy()
        rows.extend(s.psd for s in b)
        t.extend((s.start,s.stop,s.t0,s.t1) for s in b)
        segments+=1
    if not rows:
        raise ValueError("Aucune FFT complète")
    p=np.asarray(rows)
    hz=cfg.b.grid(f.fs/cfg.factor)[0]
    power=p.sum(axis=1)*(hz[1]-hz[0])
    parseval=float(np.max(abs(power-direct)/np.maximum(direct,1.e-30)))
    return p,t,hz,dict(block=block,blocks=segments,fs=f.fs,pairs=f.end,windows=len(t),
                     parseval_max_relative_error=parseval,iq_sha256=digest.hexdigest())


def check(path):
    first=next(iter_wav(path))
    factor=round(first.fs/2000)
    if factor<1 or factor*2000!=first.fs:
        raise ValueError("Débit entier vers 2 kéch/s requis pour ce contrôle")
    cfg=Config(Law(0),factor,FFT(8192),FFT(4000,"hann"))
    a,t,x,l=replay(path,cfg,65536)
    b,u,y,r=replay(path,cfg,20003)
    if not np.any(a):
        raise ValueError("Capture silencieuse")
    error=float(np.linalg.norm(a-b)/np.linalg.norm(a))
    checks=dict(indices_times=t==u,grid=np.array_equal(x,y),identity=l["iq_sha256"]==r["iq_sha256"],
                psd=error<=1.e-6,parseval=max(l["parseval_max_relative_error"],
                                              r["parseval_max_relative_error"])<=1.e-6)
    return dict(provenance="WAV local, provenance radio et cible non qualifiées",
                config=asdict(cfg),runs=[l,r],psd_relative_l2=error,checks=checks)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wav",type=Path,required=True)
    data=check(parser.parse_args().wav)
    print(json.dumps(data,ensure_ascii=False,indent=2))
    if not all(data["checks"].values()):
        raise SystemExit(1)
