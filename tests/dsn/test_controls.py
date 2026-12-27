"""M02. Independent synthetic noise, ON-only carrier and common fixed IF spur."""
from dataclasses import replace
import json

import numpy as np
import pytest

from deepspace.candidate import examine
from deepspace.controls import iq_hash
from deepspace.dsp import Config, FFT
from deepspace.model import Frame, Law, RF
from deepspace.storage import Reader, Writer


FS = 64
N = 128
RF_CHAIN = RF(100e6, ((8.5e9, -1),), sigma=-1, upstream=3.)
CFG = Config(Law(4., .25), 1, b=FFT(N, "boxcar"))


def injection(seed, *, amplitude=.2, tone=4., drift=.25, off=False, shift=0.):
    rng = np.random.default_rng(seed)
    t = np.arange(4096)/FS
    noise = rng.normal(size=(len(t), 2)) @ np.array([.02, .02j])
    phase = tone*t + .5*drift*t*t + shift*np.maximum(0., t-32.)
    x = noise + amplitude*np.exp(2j*np.pi*phase)
    label = "OFF" if off else "ON"
    return Frame(x.astype("<c8"), 90000 if off else 0, FS, 100e6, session=label, gain=10,
                 meta={"target": {"name": label}, "seed": seed, "polarization": "X",
                       "bandwidth_hz": FS, "agc": False})


def run(on, off, cfg=CFG, rf=RF_CHAIN, **kwargs):
    return examine(on,cfg,rf,[-.01,0.,.01],4.,off=off,off_rf=rf,**kwargs)


def test_independent_off_replay_and_frequency_frames(tmp_path):
    on = injection(351)
    off = injection(352, off=True, amplitude=0.)
    settings,r,data = run(on,off,chunk_s=4.,weights={0:.25},excluded=[(256,380)])
    witness = r["off"]
    assert witness["target_on"] == "ON" and witness["target_off"] == "OFF"
    assert not witness["limitations"] and witness["session_id"] == "OFF"
    assert witness["used"] == {"source_start": "90000", "source_end_exclusive": "92048"}
    assert witness["iq_sha256"] == iq_hash(off.slice(90000,92048))
    assert witness["used_s"] == r["used_s"] == 30
    assert not witness["counterpart"] and witness["excess_psd_at_fixed_hz"] > .07
    assert r["classification"] == "Candidat" and r["compatible"] is None
    assert r["global_p"] is r["identified_interference"] is None
    assert r["residual_hz"] == r["drift_hz_s"] == 0.
    assert r["confirmation"]["local_peak_hz"] == 0.
    assert r["confirmation"]["psd_at_fixed_hz"] > .07
    np.testing.assert_array_equal(data["on_minus_off"], data["corrected"]-data["off"])
    np.testing.assert_allclose(data["on_locked"], data["corrected"], atol=1e-14)
    np.testing.assert_allclose(data["off_locked"], data["off"], atol=1e-14)
    np.testing.assert_allclose(data["if_hz"], 1e8-7.-.25*data["time_s"], atol=1e-7, rtol=0)
    np.testing.assert_allclose(data["rf_hz"], 8.4e9+7.+.25*data["time_s"], atol=1e-6, rtol=0)
    assert r["if_hz"] == 1e8-11. and r["sky_hz"] == 8.4e9+11.
    assert r["if_span_hz"] >= 7 and r["rf_span_hz"] == r["if_span_hz"]
    assert np.min(data["zero_psd"]) > .07
    assert np.max(data["wrong"]) < np.max(data["corrected"])/5
    with Writer(tmp_path,{"provenance":"simulation"}) as writer:
        writer.write(on)
    Reader(tmp_path).save_analysis(settings,r,data)
    saved = Reader(tmp_path)
    assert saved.analyses()[0]["off"]["iq_sha256"] == witness["iq_sha256"]
    assert saved.results()[0]["off"]["used"] == witness["used"]
    with np.load(tmp_path / saved.results()[0]["data"], allow_pickle=False) as arrays:
        for name in ("off","on_minus_off","rf_hz","if_hz","fixed_rf_hz","fixed_if_hz"):
            np.testing.assert_array_equal(arrays[name], data[name])
    print("M02 injection ON et bruit indépendant", json.dumps(witness,ensure_ascii=True))


def test_off_common_fixed_spur_protects_dc_and_does_not_identify():
    on = injection(401, tone=0.,drift=0.)
    off = injection(402, tone=0.,drift=0.,off=True)
    cfg = replace(CFG, law=Law(), dc=True, balance=True)
    settings,r,d = run(on,off,cfg)
    assert all(x["quality"]["dc_protected"] for x in (r,r["off"],r["confirmation"]))
    assert r["off"]["counterpart"] and r["off"]["psd_at_fixed_hz"] > .07
    assert r["if_span_hz"] == r["rf_span_hz"] == 0.
    assert r["classification"] == "Candidat ambigu" and "stable en FI" in r["control_status"]
    assert r["compatible"] is r["identified_interference"] is r["global_p"] is None
    assert settings["controls"][1]["slope"] != 0
    assert np.min(d["zero_psd"]) > .07
    print("M02 raie FI commune",r["control_status"],r["off"]["psd_at_fixed_hz"])


def test_off_never_selects_another_model():
    on = injection(41, shift=2.)
    off = injection(42, off=True, tone=7., amplitude=.4)
    cfg = replace(CFG,law=Law(table=((0.,4.),(20.,9.),(64.,20.))))
    s,r,d = run(on,off,cfg)
    assert s["controls"][1]["table"] == ((0.,4.),(20.,-1.),(64.,-12.))
    assert r["confirmation"]["fixed_residual_hz"] == r["residual_hz"] == 0.
    assert r["confirmation"]["local_peak_hz"] == 2.
    assert r["confirmation"]["psd_at_fixed_hz"] < .001
    assert d["hz"][np.argmax(d["off"])] == 3.
    assert not r["off"]["counterpart"]
    assert r["off"]["psd_at_fixed_hz"] < .001


@pytest.mark.parametrize("kind", ["overlap","selection_copy","holdout_copy","common_noise","same_target",
                                  "center","rate","gain","polarization","agc","chain","length"])
def test_reject_incompatible_or_reused_off(kind):
    on,off = injection(17),injection(18,off=True)
    chain = RF_CHAIN
    if kind == "overlap":
        off = replace(off,session=on.session,first=1900)
    if kind == "selection_copy":
        off = replace(off,iq=on.iq[:2048].copy())
    if kind == "holdout_copy":
        off = replace(off,iq=on.iq[2048:].copy())
    if kind == "common_noise":
        off = replace(injection(17,off=True,amplitude=0.),first=0)
    if kind == "same_target":
        off = replace(off,meta={**off.meta,"target":{"name":"ON"}})
    if kind == "center":
        off = replace(off,center=off.center+1)
    if kind == "rate":
        off = replace(off,fs=65)
    if kind == "gain":
        off = replace(off,gain=12)
    if kind == "polarization":
        off = replace(off,meta={**off.meta,"polarization":"Y"})
    if kind == "agc":
        off = replace(off,meta={**off.meta,"agc":True})
    if kind == "chain":
        chain = replace(chain,sigma=1)
    if kind == "length":
        off = off.slice(90000,92046)
    with pytest.raises(ValueError,match="OFF"):
        examine(on,CFG,RF_CHAIN,[0.],4.,off=off,off_rf=chain)


def test_reject_confirmation_disguised_with_fresh_indices():
    frame = injection(907)
    clone = replace(frame,iq=np.tile(frame.iq[:2048],2))
    with pytest.raises(ValueError,match="copie"):
        examine(clone,CFG,RF_CHAIN,[0.],4.)


def test_relative_axis_and_no_off_explicit():
    on = replace(injection(190),center=None)
    s,r,data = examine(on,CFG,RF(None),[0.],4.,holdout=False)
    assert r["off"] is r["confirmation"] is r["if_hz"] is r["sky_hz"] is None
    assert "if_hz" not in data and "rf_hz" not in data
    assert "absent" in r["control_status"] and not s["holdout"]
    assert r["global_p"] is None
