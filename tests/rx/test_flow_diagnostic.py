"""Santé du flux. Aucun matériel, profil ou enregistrement extérieur."""
import numpy as np
import pytest

from deepspace.flow import inspect_iq, _center_levels, _zero_counts
from deepspace.model import Frame


def test_regular_dips_preserve_relative_origin_and_original_samples():
    fs = 8000
    x = np.full((1500,8),.25,dtype="c8")
    x[65::96] *= .5
    frame = Frame(x.ravel(),10000,fs,origin=2000)
    before = frame.iq.copy()
    report = inspect_iq(frame)
    assert "15 creux ≥ 2 dB" in report
    assert "t 1,065500 s (-6,02 dB)" in report
    assert "96,00 ms" in report and "10,42 Hz" in report
    assert "Paires I = Q = 0 · 0" in report
    np.testing.assert_array_equal(frame.iq,before)


def test_darkest_nonadjacent_intervals_are_grouped_without_implying_a_period():
    x = np.full((500,4),.25j,dtype="c8")
    for start in (12,75,111,172,251):
        x[start:start+3] *= .5
    x[112] *= .25
    report = inspect_iq(Frame(x.ravel(),0,4000))
    assert "5 creux ≥ 2 dB" in report
    assert "t 0,112500 s (-18,06 dB)" in report
    assert "régulier" not in report


def test_runs_at_edges_and_across_processing_blocks():
    x = np.full(150000,1j,dtype="c8")
    x[:5] = x[-42:] = x[64000:132000] = 0
    assert _zero_counts(x)==(68047,68000)
    assert _zero_counts(np.zeros(140000,complex))==(140000,140000)
    assert _zero_counts(np.tile([0j,1j],40000))==(40000,1)
    report = inspect_iq(Frame(np.zeros(6000,complex),0,10000))
    assert "suite 6000 (600,0000 ms)" in report
    assert "écart indéterminé" in report
    assert "panne" in report and "nan" not in report and "inf" not in report


def test_hann_absolute_psd_dc_and_symmetric_sidebands():
    # One coherent tone on one side plus DC. The tone occupies three Hann bins.
    fs = 4096
    t = np.arange(6144)/fs
    iq = .5+.125*np.exp(-2j*np.pi*250*t)
    f = Frame(iq,0,fs)
    center,noise,lo,hi,count,rbw = _center_levels(f)
    assert (lo,hi,count,rbw)==(100.,700.,3,2.)
    assert center==pytest.approx(.5**2/(1.5*rbw),rel=1e-10)
    assert noise==pytest.approx(.125**2/(rbw*602),rel=1e-10)
    assert "3 FFT Hann disjointes · RBW 2,000 Hz" in inspect_iq(f)


def test_two_megasamples_per_second_comparison_without_any_dc_correction():
    n = 1_000_000
    fs = 2*n
    x = np.random.default_rng(42).standard_normal((n,2),dtype=np.float32).view("c8").ravel()
    f = Frame(x,0,fs)
    original,_,_,_,_,_ = _center_levels(f)
    win = .5-.5*np.cos(2*np.pi*np.arange(n)/n)
    expected = abs(np.sum(win*x))**2/(fs*np.sum(win**2))
    assert original==pytest.approx(expected,rel=1e-9,abs=1e-18)
    # A true notch present at the input remains visible in the report.
    null = x-np.sum(win*x)/win.sum()
    center,noise,*_ = _center_levels(Frame(null,0,fs))
    assert center < noise*1.e-10
    assert "écart -" in inspect_iq(Frame(null,0,fs))


def test_short_input_and_invalid_branch():
    short = Frame(np.ones(5,dtype="c8"),0,2e6)
    report = inspect_iq(short)
    assert "trop court" in report and "RBW" not in report
    with pytest.raises(ValueError,match="avant décimation"):
        inspect_iq(Frame(short.iq,0,2000,stream="B"))
    with pytest.raises(ValueError,match="non finis"):
        inspect_iq(Frame(np.array([complex(np.nan)]),0,2000))
