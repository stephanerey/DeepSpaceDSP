"""Contrôles du diagnostic 8C sans enregistrement ni récepteur."""
from dataclasses import replace
import json

import numpy as np
import pytest
from scipy import signal

from deepspace.model import Frame
from tools.diagnose_8c import analyze, FC, FS, PERIOD


def noise(rng, n):
    return (rng.normal(size=n)+1j*rng.normal(size=n))/np.sqrt(2)


def imitation():
    # Géométrie du mode I, bits aléatoires, seule la partie reçue est simulée.
    rng = np.random.default_rng(20261227)
    bins = np.r_[np.arange(-850, -640), np.arange(-639, 129)]
    carriers = np.zeros((6, 76, 2048), complex)
    carriers[:, :, bins] = 1j**rng.integers(0, 4, (6, 76, len(bins)))
    carriers[:, 0] = carriers[0, 0]  # premier symbole répétitif
    samples = np.fft.ifft(carriers, axis=2)*2048/np.sqrt(len(bins))
    symbols = np.concatenate([samples[:, :, -504:], samples], axis=2)
    bursts = np.column_stack([np.zeros((6, 2656)), symbols.reshape(6, -1)])
    x = np.roll(signal.resample_poly(bursts.ravel(), 125, 128), 130_137)
    x *= np.exp(2j*np.pi*182*np.arange(len(x))/FS)
    return (.1*(x+.8*noise(rng, len(x)))).astype("complex64")


def test_iq_periodicity_and_welch_display():
    x = imitation()
    frame = Frame(x, 123, FS, FC, session="private_session", meta={"device": "private_device"})
    report = analyze([frame.slice(i, min(i+65536, frame.end))
                      for i in range(frame.first, frame.end, 65536)])
    assert "private" not in json.dumps(report, allow_nan=False)
    s = report["spectra"]
    assert s["count"] == len(x)//2000
    assert s["right_minus_left_db"] < -3
    assert 127 <= s["steepest_fall_khz"][0] <= 129
    for target in ("engine", "trace", "waterfall"):
        assert s[target+"_welch_max_abs_db"] < 1e-10
    t = report["timing"]
    assert abs(t["start_iq"]-130137) < 70
    assert t["null_validation_vs_mean_db"] < -2
    assert t["guard_abs_min"] > .35 and t["control_abs_mean"] < .08
    assert 460 < t["guard_width_half_amplitude_iq"] < 525
    assert t["apparent_offset_mod_1khz_hz"] == pytest.approx(182, abs=5)
    assert t["frame_lag_first_symbol"] > .45
    assert t["frame_lag_other_symbols_mean"] < .05
    peak = t["product_spectrum"]["peaks"][0]
    assert peak["observed_hz"] == pytest.approx(77/.096, abs=1.)
    assert peak["vs_local_median_db"] > 15
    parts = t["subbands"]["by_center_hz"]
    assert parts["-370000"]["guard_product_over_power"] > .5
    assert parts["370000"]["guard_product_over_power"] < .04


def test_spectral_step_without_ofdm():
    rng = np.random.default_rng(37)
    n = 5*PERIOD
    z = np.fft.fft(noise(rng, n))
    z[np.fft.fftfreq(n, 1/FS) > 128_000] *= 10**(-5/20)
    frame = Frame((.1*np.fft.ifft(z)).astype("complex64"), 0, FS, FC)
    report = analyze([frame])
    assert report["spectra"]["right_minus_left_db"] == pytest.approx(-5, abs=.2)
    t = report["timing"]
    assert t["lag_iq"]["2000"] < .01
    assert abs(t["null_validation_vs_mean_db"]) < .3
    assert t["guard_abs_mean"] < .06
    assert t["frame_lag_first_symbol"] < .05


def test_reject_ambiguous_iq():
    f = Frame(np.arange(32, dtype="complex64"), 0, FS, FC)
    for frames, msg in [
        ([], "Aucun"),
        ([f], "quatre périodes"),
        ([f, replace(f, first=f.end+1)], "discontinue"),
        ([f, replace(f, first=f.end, segment="S2")], "discontinue"),
        ([replace(f, center=FC+1000)], "200 MHz"),
        ([replace(f, fs=2_048_000)], "2 Méch"),
        ([replace(f, stream="B")], "réservé"),
        ([replace(f, iq=f.iq*np.nan)], "non finis"),
    ]:
        with pytest.raises(ValueError, match=msg):
            analyze(frames)
