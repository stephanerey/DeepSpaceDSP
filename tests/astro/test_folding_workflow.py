"""Parcours de mesure pour un banc de puissances fourni par l'opérateur."""
from dataclasses import replace
import json

import numpy as np
import pytest

from deepspace.filterbank import Series
from deepspace.folding import analyse
from deepspace.pulsar import Model,delays
from deepspace.storage import publish


def sample():
    f=np.linspace(1500.,1300.,32)
    t=np.arange(12800)*.001
    lag=delays(f,26)
    d=np.remainder(t[:,None]-lag+.2*.32,.32)-.16
    p=1.+np.exp(-.5*(d/.003)**2)
    weight=np.ones_like(p)
    weight[2000:2100,:]=0
    weight[:,10]=0
    return Series(p,weight,f,.001,source="simulation")


def test_local_search_and_exports(tmp_path):
    series=sample()
    model=Model(.32,26)
    arrays,report=analyse(series,model,step_us=1000,subints=8,bins=128)
    assert report["local_search"]["selected_period_s"]==pytest.approx(.32)
    assert report["local_search"]["confirmation_rows"]==[6400,12800]
    assert report["local_search"]["confirmation_peak_bin"] in (37,38,39)
    assert report["masked_channels"]==[10] and report["lost_intervals"]==1
    assert report["turns_observed"]==40
    assert abs(report["halves_peak_bins"][0]-report["halves_peak_bins"][1])<=1
    assert abs(report["subband_peak_bins"][0]-report["subband_peak_bins"][1])<=1
    np.testing.assert_allclose(arrays["gaps_s"],[[1.9995,2.0995]])
    assert arrays["wrong_time"].shape==(8,128)
    assert arrays["raw_frequency"].shape==(32,128)
    assert np.isnan(arrays["phase_frequency"][10]).all()
    publish(tmp_path/"controle.json",report)
    assert json.loads((tmp_path/"controle.json").read_text(encoding="utf-8"))["phase"]=="relative"
    assert len(report["input_sha256"])==64
    print("PS05",report["halves_peak_bins"],report["subband_peak_bins"],report["turns_observed"])


def test_refuse_unknown_phase_and_sample_period():
    series=sample()
    model=Model(.32,26)
    with pytest.raises(ValueError):
        analyse(series,model,witness_us=0)
    with pytest.raises(ValueError):
        analyse(replace(series,dt_s=1.),model)
    with pytest.raises(ValueError):
        analyse(series,replace(model,frame="topocentric",name="A",epoch_mjd=61000.,
           site="simulation",position="test",provenance="simulation",valid_mjd=(61000.,61001.)))
