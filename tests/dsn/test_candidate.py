from dataclasses import replace
import numpy as np
import pytest
from deepspace.timeline import simulation
from deepspace.candidate import examine,verify,Hypothesis
from deepspace.dsp import Config,Law
from deepspace.model import RF
from deepspace.storage import Reader,Writer


def test_candidate_and_reopen(tmp_path):
    f=next(simulation(seconds=8,block=160000))
    cfg=Config()
    settings,r,data=examine(f,cfg,RF(f.center),[-2,0,2],100)
    assert r['residual_hz']==0 and r['drift_hz_s']==0
    assert r['confirmation']['local_peak_hz']==0
    assert r['selection']['source_end_exclusive']==r['confirmation']['used']['source_start']
    assert np.array_equal(data['difference'],data['corrected']-data['fixed'])
    with Writer(tmp_path,{"provenance":"simulation"}) as w:
        w.write(f)
    reader=Reader(tmp_path)
    parent=reader.save_analysis(settings,r,data)
    alt=replace(cfg,law=Law(3120,1.9))
    conf,r2,d2=examine(f,alt,RF(f.center),[-2,0,2],100,chunk_s=1.,weights={1:0.})
    reader.save_analysis(conf,r2,d2,parent)
    check=Reader(tmp_path)
    assert len(check.results())==2 and check.analyses()[1]['parent']==parent
    assert check.results()[0]['used_s']>check.results()[1]['used_s']
    assert np.array_equal(check.extract(0,f.end),f.iq)


def test_refuse_confirmation():
    f=next(simulation())
    h=Hypothesis(f.session,f.segment,(0,100),0,f.fs,Law(),0,0,0,100,"hann",1)
    with pytest.raises(ValueError,match="Confirmation"):
        verify(h,f)
