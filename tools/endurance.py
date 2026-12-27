"""Banc RX avec deux vues Qt, DDC et stockage réel. 30 s par défaut. Huit heures sur demande."""
import argparse
from dataclasses import asdict,replace
from datetime import datetime,timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from shutil import disk_usage
from tempfile import TemporaryDirectory
from time import monotonic,sleep
from uuid import uuid4

import numpy as np
import psutil
from PyQt5 import QtCore as C,QtWidgets as W
from deepspace.dsp import Channel,Config,FFT
from deepspace.model import RF
from deepspace.pipeline import Pipeline
from deepspace.storage import Reader,estimate,publish
from deepspace.timeline import simulation
from deepspace.views import Scope
from .charge import FS, RATES, N, SEED, MIB, ROOT, OUT, queue_bytes


def source(duration,digest):
    for frame in simulation(fs=FS, seconds=duration, block=N, seed=SEED):
        q = np.rint(frame.iq.view("<f4")*16384)
        if np.max(abs(q)) >= 32768:
            raise ValueError("Écrêtage de la source synthétique")
        raw = q.astype("<i2")
        digest.update(raw)
        x = raw.astype("<f4").view("<c8")/np.float32(32768)
        yield replace(frame, iq=x, meta={**frame.meta, "format":"CS16","gain_linear":.5})


def readback(path, cfg, duration, digest):
    reader=Reader(path)
    radius=Channel(cfg.factor).radius
    counts={k:sum(p["count"] for p in reader.parts if p["product"]==k) for k in RATES}
    expected={"A":FS*duration,"B":(FS*duration-2*radius+cfg.factor-1)//cfg.factor}
    snippets={}
    for key in counts:
        stride,first=(1,0) if key=="A" else (cfg.factor,radius)
        for label,n in (("start",0),("mid",counts[key]//2),("end",counts[key]-256)):
            if not 0<=n<=counts[key]-256:
                continue
            begin=first+n*stride
            data=reader.extract(begin,begin+256*stride,key)
            snippets[key+"_"+label]=sha256(data).hexdigest()
    h=sha256()
    for part in reader.parts:
        if part["product"]=="A":
            with (path/part["file"]).open("rb") as file:
                while data:=file.read(4*MIB):
                    h.update(data)
    return dict(pairs=counts, expected=expected, excerpts=snippets, source_sha256=digest.hexdigest(),
                archived_sha256=h.hexdigest(), verified=counts==expected and len(snippets)==6
                and h.digest()==digest.digest() and not reader.incomplete)


def run(app, duration, home):
    full=duration==28800
    prefix="endurance_8h" if full else "charge_qt"
    process=psutil.Process()
    budget=estimate(duration,RATES,disk_usage(home).free)
    if not budget["enough"]:
        raise OSError("Volume insuffisant avec la marge de 10 %")
    cfg=Config(factor=1000,a=FFT(N),b=FFT(4000))
    p=Pipeline(cfg)
    rf=RF(100e6)
    window=W.QWidget()
    window.resize(1360,800)
    box=W.QHBoxLayout(window)
    scopes={k:Scope(k) for k in "AB"}
    for scope in scopes.values():
        scope.restore({"fill":False,"history":90})
        box.addWidget(scope)
    window.show()
    app.processEvents()
    digest=sha256()
    path=home/"session"
    p.record(path,"AB",{"provenance":"simulation","formats":{"A":"ci16_le","B":"cf32_le"}})
    info=dict(created=datetime.now(timezone.utc).isoformat(),duration_s=duration,seed=SEED,
              source="simulation CS16, aucun pilote SDR",os=platform.platform(),cpu=platform.processor(),
              python=platform.python_version(),qt=C.QT_VERSION_STR,numpy=np.__version__,platform=app.platformName(),
              config=asdict(cfg),display={"fill":False,"history":90},budget=budget,free_before=disk_usage(home).free,session=str(path) if full else None)
    if full:
        publish(home/"profil.json",info)
    latency=[]
    samples=[]
    peak_iq=peak_rss=frames=lag=0
    start=last=monotonic()
    next_tick,next_sample,next_command=start,start+10,start+1
    process.cpu_percent()
    p.start(source(duration,digest),realtime=True,live=True)
    aborted=None
    log=home/"charge.jsonl" if full else OUT/"charge_qt.jsonl"
    try:
        with log.open("w",encoding="utf-8") as file:
            while True:
                app.processEvents()
                now=monotonic()
                if now<next_tick and not p.done.is_set():
                    sleep(.003)
                    continue
                next_tick=max(next_tick+.1,now)
                batch=p.drain()
                for key,row,settings in batch:
                    scopes[key].push(row,rf,settings.law)
                if batch:
                    frames+=1
                if now>=next_command:
                    before=monotonic()
                    view=scopes["A"]
                    view.restore({"palette":("Aurore","Océan")[len(latency)%2]})
                    view.flush()
                    app.processEvents()
                    latency.append((monotonic()-before)*1e3)
                    next_command=now+1.
                queued=queue_bytes(p.work,False)+queue_bytes(p.disk,True)+p.waiting_bytes
                peak_iq=max(peak_iq,queued)
                rss=process.memory_info().rss
                elapsed=now-start
                if elapsed>=900 or not full:
                    peak_rss=max(peak_rss,rss)
                lag=max(lag,p.lag)
                if now>=next_sample or p.done.is_set():
                    free=disk_usage(home).free
                    row=dict(elapsed_s=elapsed,rss=rss,queue_bytes=queued,lag_ms=1000*p.lag,
                             cpu_pct=process.cpu_percent(),free=free,written=p.counts["bytes"],
                             rate_Bps=(p.counts["bytes"]-(samples[-1]["written"] if samples else 0))/max(.001,now-last),
                             accepted=p.timeline.stats["accepted"],counters=dict(p.counts))
                    file.write(json.dumps(row)+"\n")
                    file.flush()
                    samples.append(row)
                    last=now
                    next_sample+=10
                    if free<max(2**30,.1*budget["bytes"]):
                        aborted="Marge disque épuisée"
                if p.done.is_set():
                    break
                if p.error or elapsed>duration*1.05+10 or (home/"STOP").exists():
                    aborted=p.error or "Arrêt demandé ou durée dépassée"
                if aborted:
                    break
    finally:
        p.close(timeout=45)
        for scope in scopes.values():
            scope.flush()
        app.processEvents()
        window.grab().save(str(OUT/(prefix+".png")))
        window.close()
    wall=monotonic()-start
    result=readback(path,cfg,duration,digest) if not aborted and not p.error else {}
    p95=float(np.percentile(latency,95)) if latency else None
    diff=None
    if full and not aborted and samples[-1]["elapsed_s"]>=duration-10:
        first=[x["rss"] for x in samples if 900<=x["elapsed_s"]<4500]
        last_hour=[x["rss"] for x in samples if x["elapsed_s"]>duration-3600]
        if first and last_hour:
            diff=float(np.median(last_hour)-np.median(first))
    checks=dict(iq_integrity=result.get("verified",False), clean=not p.error and not aborted,
                no_loss=not any(n for k,n in p.counts.items() if k.endswith("_lost")),
                clock=abs(wall-duration)<=max(2,.005*duration),queues=peak_iq<=256*MIB,
                rss=peak_rss<=2048*MIB,commands=p95 is not None and p95<=250,
                two_views=all(v.last is not None for v in scopes.values()))
    if full:
        checks["stability"]=diff is not None and diff<=128*MIB
    info.update(elapsed_s=wall,refresh_hz=frames/wall,rss_peak=peak_rss,queues_peak=peak_iq,
                responsiveness_p95_ms=p95,command_count=len(latency),lag_max_ms=lag*1000,
                stability_delta_bytes=diff,checks=checks,counters=dict(p.counts),failure=aborted or p.error,
                readback=result,endurance_qualified=full and all(checks.values()))
    publish(OUT/(prefix+".json"),info)
    print(json.dumps({k:v for k,v in info.items() if k not in ("config","readback")}))
    return all(checks.values())


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--huit-heures",action="store_true",help="Conserve les sessions, environ 231 Go")
    args=parser.parse_args()
    os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
    os.environ.setdefault("QT_QPA_FONTDIR","C:/Windows/Fonts")
    app=W.QApplication.instance() or W.QApplication([])
    app.setStyle("Fusion")
    OUT.mkdir(exist_ok=True)
    if args.huit_heures:
        home=ROOT/"sessions"/("endurance-"+uuid4().hex[:10])
        home.mkdir(parents=True)
        print(home,flush=True)
        ok=run(app,28800,home)
    else:
        with TemporaryDirectory(dir=ROOT,prefix=".charge-") as home:
            ok=run(app,30,Path(home))
    if not ok:
        raise SystemExit(1)


if __name__=="__main__":
    main()
