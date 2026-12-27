"""AC11 • grille du PRD, intégration de bande et fenêtre WSJT-X Echo."""

import numpy as np
import pytest

from deepspace.dsp import FFT
from deepspace.model import Frame, RF
from deepspace.spectroscopy import HI_REST, demo, echo, hi_line, import_wsjt, radio_velocity


def test_ac11():
    report, a = demo()
    assert report["passed"] and report["hi_error_hz"] <= 50
    assert report["rest_velocity_kms"] == 0.
    assert report["minus_10khz_kms"] == pytest.approx(2.11, abs=.005)
    assert report["hi"]["peak"] == pytest.approx(.02)
    assert report["hi"]["width_hz"] == pytest.approx(5000.)
    assert np.array_equal(np.isnan(a["hi_line"]), a["hi_mask"])
    assert np.isfinite(a["hi_sigma"][~a["hi_mask"]]).all()
    assert np.all(np.diff(a["hi_velocity_kms"]) < 0)
    assert report["energy_error_relative"] <= .01
    assert report["echo10"]["peak"] == pytest.approx(4*report["echo40"]["peak"], rel=1e-6)
    assert np.array_equal(a["echo_hz"], np.arange(-150., 150.25, .5))
    for width in (10, 40):
        result = report[f"echo{width}"]
        assert result["width_hz"] == pytest.approx(width, abs=.25)
        assert result["integral"] == pytest.approx(1., abs=1e-6)
        assert result["delay_s"] is None and result["energy"] == result["integral"]
    for case in ("hi_noisy", "echo10_noisy", "echo40_noisy"):
        row = report[case]
        assert all(row[field] > 0 for field in ("center_sigma_hz", "width_sigma_hz", "integral_sigma"))
        print("AC11", case, row["center_hz"], row["width_hz"], row["integral"], row["integral_sigma"])
    print("AC11 HI", report["hi_error_hz"], "Hz", report["minus_10khz_kms"],
          "km/s E relative", report["energy_error_relative"])


def test_hi_on_input_a_and_masks():
    # Une FFT de 2048 points à pas de 50 Hz, axe ciel inversé par l'OL haut.
    n, fs = 2048, 102400
    fft = FFT(n, "boxcar")
    axis, _, _, _ = fft.grid(fs)
    rf = RF(100e6, ((HI_REST+100e6, -1),))
    sky = rf.sky(axis)
    ref = 1 + .2*axis/fs
    signal = ref * (1 + .03*np.exp(-.5*((axis-10000)/2000)**2))

    def power(amplitudes):
        transformed = np.sqrt(amplitudes*fs*n)
        samples = np.fft.ifft(np.fft.ifftshift(transformed))
        frame = Frame(samples, 0, fs, rf.center)
        return fft.power(frame.iq, frame.fs)

    on, off = power(signal), power(ref)
    off[0] = 0
    off[1] = -1
    on[2] = np.nan
    saturated = np.arange(n) == 3
    rfi = np.arange(n) == 4
    result, net = hi_line(sky, on, off, on_mask=saturated, off_mask=rfi)
    assert np.isnan(net[:5]).all() and result["excluded_count"] == 5
    assert result["center_hz"] == pytest.approx(HI_REST-10000, abs=25, rel=0.)
    assert result["velocity_kms"] == pytest.approx(2.11, abs=.005)
    with pytest.raises(ValueError):
        hi_line(sky, on, off, compatible=False)
    with pytest.raises(ValueError):
        hi_line(sky, on, np.zeros_like(off))
    with pytest.raises(ValueError):
        hi_line(sky, on, off, rest_hz=1.42e9)
    with pytest.raises(ValueError):
        hi_line(sky, on, off, mask=np.zeros(4, bool))


def test_frames_require_external_correction():
    for frame in ("barycentric", "LSRK", "unknown"):
        with pytest.raises(ValueError):
            radio_velocity(HI_REST, frame=frame)
    model = dict(frame="LSRK", utc="2026-01-01T10:00:00Z", coordinate_epoch="J2000",
                 ra_deg=135., dec_deg=-23., latitude_deg=45., longitude_deg=0.,
                 altitude_m=100., method="synthetic test", delta_radio_kms=1.)
    assert radio_velocity(HI_REST, frame="LSRK", correction=model) == 1.
    with pytest.raises(ValueError):
        radio_velocity(HI_REST, frame="topocentric", correction=model)
    with pytest.raises(ValueError):
        radio_velocity(HI_REST, frame="LSRK", correction=dict(model, dec_deg=100.))


def test_echo_witness_and_references():
    f = np.arange(-150., 150.25, .5)
    y = .2 + f*.0001 + .05*np.exp(-4*np.log(2)*((f-7)/10.)**2)
    result, net = echo(f, y, predicted_hz=6., predicted_spread_hz=32., path="bistatic",
                       sites=("A", "B"), convention="two-way")
    assert result["residual_hz"] == pytest.approx(1.)
    assert result["width_hz"] == pytest.approx(10.)
    assert result["delay_s"] is None and result["energy"] is None
    assert np.abs(net[:12]).max() < 1e-12
    with pytest.raises(ValueError):
        echo(f, y, predicted_hz=2.)
    mask = f == 10.
    result, net = echo(f, y, mask=mask)
    assert result["width_hz"] is None and result["coverage"] < 1.
    assert np.isnan(net[mask]).all()
    reference = dict(waveform_id="impulse-reference", clocks_aligned=True,
                     tx_utc="2026-12-26T14:00:00Z", rx_utc="2026-12-26T14:00:02.500Z",
                     instrumental_sigma_s=.01)
    assert echo(f, y, tx_reference=dict(reference, clocks_aligned=False))[0]["delay_s"] is None
    assert echo(f, y, tx_reference=dict(reference, waveform_id=None))[0]["delay_s"] is None
    dated, _ = echo(f, y, tx_reference=reference)
    assert dated["delay_s"] == 2.5 and dated["delay_sigma_s"] == .01


def test_wsjt_documented_window(tmp_path):
    # Ligne de l'illustration Echo 144 MHz, manuel WSJT-X 3.0.2. Jour de test artificiel.
    sample = "043503 4.5842 53.40 2219 18.0 1 10 -1 -9.8 0.5"
    text = tmp_path/"echo.txt"
    text.write_text("UTC Hour Level Doppler Width N Q DF SNR dBerr DT TS EchoMsg\n" + sample,
                    encoding="utf-8")
    row, = import_wsjt(text, "2000-01-01", iq_reference="A-1")
    assert row["utc"] == "2000-01-01T04:35:03+00:00" and row["doppler_hz"] == 2219
    assert row["predicted_spread_hz"] == 18. and row["audio_peak_hz"] == 1499.
    assert row["snr_db"] == -9.8 and row["snr_reference_hz"] == 2500
    assert row["phase"] is None and row["delay_s"] is None and row["iq_reference"] == "A-1"
    for invalid in ("", sample+" unknown", sample.replace("043503", "456000"),
                    sample.replace("53.40", "NaN"), sample+"\n"+sample):
        text.write_text(invalid, encoding="utf-8")
        with pytest.raises(ValueError):
            import_wsjt(text, "2000-01-01")
