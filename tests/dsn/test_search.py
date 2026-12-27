"""AC05 / AC07 · Tests of map, visible tracks and multi-resolution selection."""
import json

import numpy as np
import pytest

from deepspace import search as dsp
from deepspace.dsp import FFT
from deepspace.qualification import scores, SLOPES, FREQUENCIES


def noise(samples, seed):
    rng = np.random.default_rng(seed)
    return (rng.normal(size=samples)+1j*rng.normal(size=samples))/np.sqrt(2.)


def carrier(count, fs, f, slope=0., t0=0.):
    t = t0 + np.arange(count)/fs
    return np.exp(2j*np.pi*t*(f+.5*slope*t))


@pytest.mark.parametrize("slope", [-.02, 0., .02])
def test_map_matches_independent_reference(slope):
    x = noise(4096, 301) + .4*carrier(4096, 64., 0., slope)
    m = dsp.search(x, 64., 128, [-.02, -.01, .01, .02], span_hz=8, noise_psd=1/64)
    assert m.best_hz == 0. and m.best_slope == slope
    np.testing.assert_array_equal(m.hz, FREQUENCIES)
    np.testing.assert_array_equal(m.slopes, SLOPES)
    np.testing.assert_allclose(m.score, scores(x[None, :])[0, 1], atol=1e-10)
    assert m.tests == 165 and m.fft_cost == 6*32 and m.enbw == .5
    assert m.recommended_step == .5/64


def test_peak_invisible_first_then_cumulative():
    n, m = 128, 2000
    x = noise(m*n, 7804) + np.sqrt(.4/n)*carrier(m*n, 64., 0.)
    x[:n] += carrier(n, 64., 6.)
    assert np.argmax(abs(np.fft.fft(x[:n]))) != 0
    result = dsp.search(x, 64., n, [-.0005, .0005], span_hz=8.)
    assert result.best_hz == result.best_slope == 0.
    assert result.measurement["noise_psd"] == pytest.approx(1/64., rel=.05)
    assert result.measurement["windows"] == m
    assert result.measurement["global_p"] is None
    assert result.measurement["uncertainty"] > 0.
    print("D07", json.dumps(result.measurement, allow_nan=False))


def test_measurement_linear_power_and_signed_nondetection():
    # The signal is exactly on one bin, with an independent declared floor.
    x = .5*carrier(1280, 64., 2.)
    m = dsp.search(x, 64., 128, [0.], span_hz=5., noise_psd=.02)
    assert m.best_hz == 2.
    assert m.measurement["net_power"] == pytest.approx(.25-.02*.5)
    assert m.measurement["cn0_db_hz"] == pytest.approx(10*np.log10(.24/.02))
    assert m.measurement["snr_db"] == pytest.approx(10*np.log10(.24/.01))
    silent = dsp.search(x*0., 64., 128, [0.], span_hz=0., noise_psd=.02)
    assert silent.measurement["net_power"] == pytest.approx(-.01)
    assert silent.measurement["cn0_db_hz"] is silent.measurement["snr_db"] is None
    small = dsp.search(x[:8], 64., 8, [], span_hz=0.)
    assert small.measurement["noise_psd"] is None


@pytest.mark.parametrize("window", ["boxcar", "hann", "blackman"])
def test_c01_projection_and_leakage(window):
    f, fs, n, slope, t0 = 5., 64., 128, .02, 7.125
    x = noise(n, 334) + carrier(n, fs, f, slope, t0)
    match = dsp.replica(x, fs, f, slope, window=window, t0=t0)
    t = t0 + np.arange(n)/fs
    fft = FFT(n, window)
    hz, w, _, enbw = fft.grid(fs)
    aligned = x*np.exp(-1j*np.pi*slope*t*t)
    fftbin = np.fft.fft(aligned*w)[int(f*n/fs)]/w.sum()
    np.testing.assert_allclose(match, fftbin*np.exp(-2j*np.pi*f*t0), atol=1.e-12)
    assert abs(match)**2 == pytest.approx(fft.power(aligned, fs)[hz == f].item()*enbw)
    off = carrier(n, fs, f+.5*fs/n)
    if window == "boxcar":
        ratio = abs(dsp.replica(off, fs, f))**2
        assert ratio == pytest.approx((1/(n*np.sin(np.pi/(2*n))))**2)
        print("Fuite à un demi-bin, dB", 10*np.log10(ratio))


def test_rfi_map_rejects_impulse_and_persistent_if_only_on_copy():
    n, fs, m = 128, 64., 100
    x = .1*noise(m*n, 800) + .15*carrier(m*n, fs, 0.) + .3*carrier(m*n, fs, 4.)
    x[16*n+4] += 100.
    x[32*n:33*n] *= 3.
    previous = x.copy()
    proposal = dsp.interference(x, fs, n)
    assert proposal.impulsive[16] and proposal.floor_outlier[32]
    assert proposal.fixed[72] and not proposal.fixed[64]
    a = dsp.search(x, fs, n, [0.], span_hz=8.)
    b = dsp.search(x, fs, n, [0.], span_hz=8., mask=proposal.mask)
    assert a.best_hz == 4. and b.best_hz == 0.
    assert b.count[0, 16] < m and b.count[0, 24] == 0
    np.testing.assert_array_equal(previous, x)
    with pytest.raises(ValueError):
        dsp.search(x, fs, n, [0.], mask=np.ones(n, bool))


@pytest.mark.parametrize("shift", [-7, 5])
def test_c02_masked_translation_on_independent_excerpts(shift):
    for seed in [42, 43]:
        p = abs(noise(256, seed))**2
        shifted = np.roll(p, shift)*2. + .03
        shifted[53] = 10000.
        mask = np.arange(len(p)) == 53
        answer = dsp.spectral_shift(p, shifted, .5, mask_obs=mask)
        assert answer.hz == shift*.5 and not answer.ambiguous
        assert answer.correlation == pytest.approx(1.)
        assert answer.width_hz >= .5
    periodic = np.cos(np.arange(256)*2*np.pi/8)+1
    assert dsp.spectral_shift(periodic, periodic, 1.).ambiguous
    with pytest.raises(ValueError):
        dsp.spectral_shift(np.ones(64), np.ones(64), 1.)


def test_tracker_keeps_ids_despite_swapped_rank_and_crossing():
    f = np.arange(-100, 101)*.1
    tracker = dsp.Tracker(1.4, max_missed=1)
    records = []
    for t in range(10):
        p = np.zeros_like(f)
        if t < 8:
            p += (3. if t % 2 else 1.) * np.exp(-.5*((f-(t-3))/.18)**2)
        if t < 6:
            p += (1. if t % 2 else 3.) * np.exp(-.5*((f+(t-3))/.18)**2)
        records.append({point.identifier: point for point in tracker.step(t, f, p, .5)})
    assert records[0][1].status == "acquisition"
    assert all(point.status == "ambiguïté" for point in records[3].values())
    assert records[4][1].hz == pytest.approx(1.)
    assert records[4][2].hz == pytest.approx(-1.)
    assert records[5][1].drift == pytest.approx(1.)
    assert records[5][1].width > .3
    assert records[6][2].status == "recherche" and records[7][2].status == "perte"
    assert records[9][1].status == "perte" and not tracker.active


def test_d11_two_stage_multiresolution_and_complete_campaign():
    x = noise(512, 889) + 2.*carrier(512, 32., 1., .03)
    best, stages = dsp.multiresolution(x)
    assert best["hz"] == pytest.approx(1.) and best["slope"] == pytest.approx(.03)
    assert len(stages) == 2 and best["tested"] > 156
    assert stages[0].coarse.shape == (3, 9, 2)
    assert stages[1].coarse.shape == (3, 17, 2)
    assert best["score"] == max(max(stage.coarse.max(), stage.fine.max()) for stage in stages)
    report, arrays = dsp.qualify_multires()
    assert report["upper_limit_met"]
    assert report["runs"][0]["input_sha256"] != report["runs"][1]["input_sha256"]
    assert report["threshold"] == np.quantile(arrays["calibration"], .995, method="higher")
    assert report["fixed_q995"] < report["threshold"]
    assert np.all(arrays["validation"] >= arrays["fixed"]-1e-12)
    print("D11", json.dumps(report, allow_nan=False))


def test_invalid_inputs():
    x = noise(128, 12)
    for kwargs in ({"widths": (2,)}, {"noise_psd": -1}, {"span_hz": -1.}):
        with pytest.raises(ValueError):
            dsp.search(x, 64., 128, [0.], **kwargs)
    with pytest.raises(ValueError):
        dsp.qualify_multires(seeds=(42, 42))
    with pytest.raises(ValueError):
        dsp.MultiPlan(sizes=(63, 64))
