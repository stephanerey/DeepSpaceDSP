from dataclasses import asdict,replace
import hashlib
import numpy as np
import pytest
from deepspace.timeline import simulation
from deepspace.pipeline import Pipeline
from deepspace.dsp import Config,Engine,FFT,Law
from deepspace.storage import Writer,Reader


def test_ac01_files(tmp_path):
    cfg=Config(Law(3120,2),1000,FFT(8192),FFT(250))
    def reduce(path,block):
        e=Engine(cfg)
        r=Reader(path)
        rows=[p for f in r.frames(block=block) for p in e.process(f)[1]]
        return ([(s.start,s.stop,s.t0,s.t1) for s in rows],rows[0].hz,np.stack([s.psd for s in rows]))
    n=2_000_000
    x=next(simulation(fs=n,seconds=1,block=n))
    print("AC01 SHA256 A",hashlib.sha256(x.iq).hexdigest())
    # Coupures de fichiers et blocs de transport incommensurables.
    for parts,limit in [(1,n),(100,20003)]:
        path=tmp_path/str(parts)
        with Writer(path,dict(provenance="simulation",processing=asdict(cfg)),limit*8) as w:
            w.write(x)
        assert len(Reader(path).parts)==parts
    i,h,p=reduce(tmp_path/"1",65536)
    j,h2,p2=reduce(tmp_path/"100",8011)
    assert i==j and len(i)==7 and np.array_equal(h,h2)
    err=np.linalg.norm(p-p2)/np.linalg.norm(p)
    print("AC01 1 vs 100 files L2",err,"N",len(i))
    assert err<=1e-6


def run_capture(path,consume):
    p=Pipeline()
    p.record(path,context={"provenance":"simulation"})
    p.start(simulation(seconds=8))
    while not p.done.wait(.005):
        if consume:
            p.drain()
    p.close()
    assert not p.error and p.writer_state=="Clos"
    r=Reader(path)
    assert [part['product'] for part in r.parts]==['A','B']
    return r,p


def test_independent_render(tmp_path):
    r,p=run_capture(tmp_path/"normal",True)
    other,q=run_capture(tmp_path/"frozen",False)
    assert np.array_equal(p.cumulative,q.cumulative)
    assert [x['sha256'] for x in r.parts]==[x['sha256'] for x in other.parts]
    assert p.useful==q.useful==7.5
    assert np.array_equal(p.extract(3034,5555),r.extract(3034,5555))
    assert len(q.drain())==95
    replay=Pipeline().start(r.frames(block=1234))
    assert replay.done.wait(10)
    assert not replay.error and np.allclose(p.cumulative,replay.cumulative,rtol=1e-6,atol=0)


def test_overload_and_expired_capture(tmp_path):
    p=Pipeline(Config(Law(3120.,2.,valid_until=.5)),capacity=1)
    p.record(tmp_path/"expired")
    p.start(simulation(seconds=2))
    assert p.done.wait(10)
    assert p.reason and p.last.end==40000 and p.useful==0
    assert Reader(p.path).parts[0]["count"]==40000
    p=Pipeline(capacity=1)
    p.live=True
    for f in simulation(seconds=1):
        p._dispatch(f)
    assert p.counts['dsp_alarm'] and p.counts['dsp_full'] and p.counts['DSP_lost']==18000
