from dataclasses import replace
from hashlib import sha256
import numpy as np
import pytest
from scipy import signal
from deepspace.timeline import Timeline,simulation
from deepspace.dsp import Frame,Engine,Config,Law,FFT,Channel,diagnose
from deepspace.model import RF


def test_ac02():
    t=Timeline()
    f=Frame(np.ones(1000,complex),0,1000)
    out=[]
    for j,k in enumerate([0,2000,1000,1000,4000,3000]):
        out.extend(t.accept(replace(f,first=k),.2 if j==5 else .01*j))
    assert [r.first for r in out]==[0,1000,2000,4000]
    assert t.stats['accepted']==4000 and t.stats['duplicate_samples']==1000
    assert ('gap',3000,4000) in t.events and t.stats['late']==1
    e=Engine(Config(Law(),1,FFT(1500),FFT(2000)))
    assert [p.start for r in out for p in e.process(r)[1]]==[0]
    for changes in [dict(epoch=2),dict(fs=2000),dict(center=1),dict(gain=2),
                    dict(meta={"discontinuity":True})]:
        f=replace(f,**changes)
        assert t.accept(f)
    assert all(t.stats[k] for k in ['epoch','retune','calibration','unknown_loss'])


def test_overlaps():
    t=Timeline()
    a=Frame(np.ones(100,complex),0,100)
    t.accept(a)
    assert t.accept(replace(a,first=50))[0].count==50
    assert not t.accept(replace(a,first=100,iq=-a.iq))
    assert t.stats['conflict']==1


@pytest.mark.parametrize('sign',[-1,1])
@pytest.mark.parametrize('slope',[-.02,.02])
@pytest.mark.parametrize('up',[0.,40.])
def test_ac03(sign,slope,up):
    plan=RF(1e8,((8.4e9-sign*100e6,sign),),1,up)
    assert plan.a(8400000120)==sign*120-up
    q=sign*120-up
    t=np.arange(4000)/2000
    x=np.exp(2j*np.pi*(q*t+.5*slope*t*t))
    law=Law(q,slope)
    assert np.max(abs(law.mix(x,t)-1))<1e-10
    assert plan.sky(0,law.evaluate(0)[0])==8400000120
    assert plan.advice([900,995],2000,20)[0]<0
    rev=RF(100,((1e6,-1),(2000,1)),-1,50)
    assert rev.sky(rev.a(999999))==999999


def test_expiry_and_gain():
    x=Frame(np.ones(2000,complex),0,2000)
    e=Engine(Config(Law(valid_until=1,target="A"),1))
    a,b,_=e.process(x)
    assert len(b)==2 and len(a)==1
    a,b,_=e.process(replace(x,first=2000))
    assert e.reason and not b and a and e.count==2
    new=Engine(replace(e.cfg,law=Law(target="B")))
    assert new.count==0
    assert len(new.process(replace(x,first=4000))[1])==2
    y,d=diagnose(x.iq)
    assert d['clipped']==2000 and d['dc_abs']==1 and (y==1).all()
    assert not diagnose(x.iq,True)[0].any()
    law=Law.utc([(10,0),(11,50),(12,25)],10)
    assert law.evaluate(2)[1]==62.5
    with pytest.raises(ValueError):
        law.evaluate(2.1)
    assert Law.utc([(0,1),(1,1)],0,rf=RF(10),nominal=20).evaluate(0)[0]==10


def test_ddc_response():
    c=Channel(1000)
    f=np.linspace(-800,800,321)
    fs=2e6
    response=np.ones_like(f)
    for stage in c.stages:
        response*=abs(signal.freqz(stage.h,worN=f,fs=fs)[1])
        fs/=stage.m
    ripple=np.ptp(20*np.log10(response))
    assert ripple<=.1
    # Injections individuelles sur les images de chacun des trois étages.
    levels=[]
    for hz in [0,800,1200,2000,2800,19200,20000,20800,199200,200000,200800,-399400]:
        chan=Channel(1000)
        x=np.exp(2j*np.pi*hz*np.arange(160000)/2e6)
        b=chan.push(Frame(x,0,2e6))
        assert b.first==c.radius and b.fs==2000
        ref=x
        for stage in chan.stages:
            ref=signal.fftconvolve(ref,stage.h,mode='valid')[::stage.m]
        assert np.allclose(b.iq,ref,atol=2e-11)
        levels.append(np.max(abs(b.iq)))
    reject=-20*np.log10(max(levels[2:])/levels[0])
    print("AC01 ripple_dB",ripple,"rejection_dB",reject,"delay_samples",c.radius)
    assert reject>=80 and abs(20*np.log10(levels[1]/levels[0]))<=.1


def test_stream_silence():
    f=Frame(np.zeros(4000,complex),0,2000)
    assert (Engine(Config(Law(),1)).process(f)[1][0].psd==0).all()
    x=np.concatenate([f.iq for f in simulation(seconds=1,block=123)])
    y=np.concatenate([f.iq for f in simulation(seconds=1,block=100)])
    assert np.array_equal(x,y)
