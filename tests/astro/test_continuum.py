from dataclasses import replace
from datetime import datetime
import json

import numpy as np
import pytest

from deepspace import continuum as c
from deepspace.model import Frame
from deepspace.telemetry import PointingHistory


@pytest.fixture(scope="module")
def result():
    return c.reference()


def test_ac09_plateaux_calibration_stability(result):
    report, a = result
    y = report["on_off"]
    assert y["y"] == pytest.approx(1.02, abs=1.e-6)
    assert y["on"] == pytest.approx(1.02) and y["off"] == pytest.approx(1.)
    assert y["excess"] == pytest.approx(.02)
    assert y["db"] == pytest.approx(10*np.log10(1.02))
    assert y["gain_verified"] and y["used_s"] == 90.
    assert not a["valid"][a["labels"] < 0].any()
    assert y["unit"] == "relative"
    assert report["calibration"]["y"] == 2.
    assert report["calibration"]["trx_k"] == pytest.approx(100., abs=.01)
    assert report["calibration"]["uncertainty_k"] == pytest.approx(.5)
    assert a["allan_stationary"][-1] < a["allan_drift"][-1]
    assert a["sigma_stationary"][-1] < a["sigma_drift"][-1]
    assert a["allan_stationary"][0] == pytest.approx(a["ideal_sigma"][0]**2, rel=.05)
    assert report["stability"]["best_tau_s"] < a["tau_s"][-1]
    print("AC09", y["y"], report["calibration"]["trx_k"], report["stability"])


def test_input_branch_and_masked_bands():
    t = np.arange(600)/100.
    x = .4*np.exp(2j*np.pi*7*t) + .1*np.exp(-2j*np.pi*14*t)
    x[250] = 1.+0j
    f = Frame(x, 2**53 + 1, 100., origin=2**53+1, gain=12., meta=dict(agc=False))
    raw = c.power_series(f, 1.)
    assert raw.metadata["first"] == str(2**53+1)
    assert raw.valid.tolist() == [True, True, False, True, True, True]
    assert raw.power[2] == pytest.approx(np.mean(abs(x[200:300])**2))
    np.testing.assert_allclose(raw.power[raw.valid], .17)
    assert raw.bandwidth_hz == 100.
    mask = np.arange(100) == 36
    first = c.power_series(f, 1., band_hz=[(-15., -13.), (6., 8.)], mask=mask)
    np.testing.assert_allclose(first.power[first.valid], .16)
    assert first.bandwidth_hz == 3.
    second = c.power_series(f, 1., band_hz=(-15., -13.))
    np.testing.assert_allclose(second.power[second.valid], .01)
    np.testing.assert_array_equal(f.iq, x)
    with pytest.raises(ValueError):
        c.power_series(replace(f, stream="B"), 1.)
    with pytest.raises(ValueError):
        c.power_series(f, 1., mask=np.ones(100, bool))


def test_interpolation_exclusions_and_unknown_gain():
    t = np.array([0., 1., 2., 3., 4., 5., 8., 9.])
    p = np.array([1., 1.1, 80., 1., .9, 70., 1.8, 1.9])
    labels = [1, 1, 1, 0, 0, 0, 1, 1]
    series = c.Series(t, p, .01, True, 1., 1000.,
                      dict(moving=t == 2., stabilizing=t == 5.))
    y = c.on_off_on(series, labels)
    assert y["excluded_intervals"] == [2, 5]
    assert y["on"] == pytest.approx(1.35)
    assert y["y"] == pytest.approx(1.35/.95)
    assert y["interpolation"] == pytest.approx(3./8)
    assert y["uncertainty"] > 0. and not y["gain_verified"]
    assert y["unit"] == "relative"
    with pytest.raises(ValueError):
        c.on_off_on(replace(series, power=p*(np.asarray(labels) == 1)), labels)
    with pytest.raises(ValueError):
        c.on_off_on(series, [1]*8)


@pytest.mark.parametrize("key,setting", [
    ("gain_db", [12, 12, 12, 12, 14, 14]),
    ("band_id", ["left", "left", "right", "right", "left", "left"]),
    ("mask_id", [1, 1, 1, 1, 1, 2]),
    ("agc", True),
    ("profile", ["A", "B", "B", "B", "B", "B"]),
    ("center_hz", [2., 2., 2., 2., 2., 3.]),
])
def test_ac09_refuse_noncomparable_settings(key, setting):
    data = c.Series(np.arange(6), np.ones(6), .01, True, 1., 100., {key: setting})
    with pytest.raises(ValueError, match=key):
        c.on_off_on(data, [1, 1, 0, 0, 1, 1])
    assert np.all(data.power == 1.)


def test_calibration_domain(tmp_path):
    profile = c.Calibration("chain", 10., 1.e6, 2.e6, 100., 10., 20., .01, -80., .3, "ref")
    path = tmp_path/"level.json"
    profile.save(path)
    restored = c.Calibration.load(path)
    args = dict(calibration=restored, chain="chain", gain_db=10., center_hz=1.5e6, at_s=15., agc=False)
    value = c.level(.1, 100., **args)
    assert value["unit"] == "dBm" and value["density_unit"] == "dBm/Hz"
    assert value["value"] == pytest.approx(-70.)
    assert value["density"] == pytest.approx(-90.)
    assert value["uncertainty_db"] == .3
    for changes in (dict(gain_db=11.), dict(agc=True), dict(at_s=20.), dict(center_hz=1.e6),
                    dict(calibration=None), dict(chain="other")):
        relative = c.level(.1, 100., **(args | changes))
        assert relative["unit"] == "dBFS" and relative["value"] == pytest.approx(-10.)
        assert relative["density_unit"] == "dBFS/Hz" and relative["density"] == pytest.approx(-30.)
    path.write_text(json.dumps({"schema": "level/2.0"}), encoding="utf-8")
    with pytest.raises(ValueError):
        c.Calibration.load(path)
    for hot in (1., 1.001, 4.):
        with pytest.raises(ValueError):
            c.hot_cold(hot, 1., 300., 100., sigma_hot=.01)


def test_allan_no_pair_crosses_a_gap():
    series = c.Series([0., 1., 3., 4.], [1., 3., 5., 7.], .1, True, 1., 1.)
    a = c.stability(series, [1, 2])
    assert list(a["pairs"]) == [2, 0]
    assert a["allan"][0] == pytest.approx(.5*(2/4)**2)
    assert np.isnan(a["allan"][1])
    masked = c.Series(np.arange(5), [1., 3., 99., 5., 7.], .1,
                      [True, True, False, True, True], 1., 1.)
    np.testing.assert_allclose(c.stability(masked, [1, 2])["allan"], a["allan"])


def test_ac10_fit_and_detection_independent(result):
    report, a = result
    expected = np.zeros((3, 601), bool)
    expected[1, 315:365] = True
    np.testing.assert_array_equal(c.contamination(a["transit_ideal"]), expected)
    np.testing.assert_array_equal(a["transit_mask"], expected)
    np.testing.assert_array_equal(a["transit_detected"], expected)
    ideal = report["transit"]["ideal"]
    assert ideal["center_deg"] == pytest.approx(.2, abs=.01)
    assert ideal["height"] == pytest.approx(.02, rel=.02)
    assert ideal["fwhm_deg"] == pytest.approx(1., rel=.02)
    assert ideal["slope_per_degree"] == pytest.approx(.001)
    assert a["visits"][350] == 2 and a["visits"][10] == 3
    np.testing.assert_allclose(a["combined"]-a["fitted"], a["residual"])
    noisy, clean = report["transit"]["noisy"], report["transit"]["clean"]
    assert noisy["rms"] > 0 and noisy["sigma_center_deg"] > 0
    assert abs(noisy["center_deg"] - clean["center_deg"]) <= .01
    print("AC10", noisy, report["map"])


def test_map_and_dated_pointing(result):
    report, a = result
    missing = a["map_mask"]
    assert report["map"]["empty"] == int(missing.sum()) > 0
    for name in ("map_power", "map_sigma", "map_seconds"):
        assert np.isnan(a[name][missing]).all()
        assert np.isfinite(a[name][~missing]).all()
    assert np.nansum(a["map_seconds"]) == report["map"]["useful_s"]
    s = c.Series(np.arange(5), [1., 2., 3., 4., 5.], .05, True, 1., 100.)
    pointing = c.Pointing([1., 3.], [1., -1.], [0., 0.], True)
    args = [np.array([-1.5, -.5, .5, 1.5]), [-.5, .5]]
    mapped = c.map_series(s, pointing, *args, max_gap_s=2.)
    np.testing.assert_allclose(mapped["map_power"], [[4., 3., 2.]])
    assert mapped["map_used"].tolist() == [False, True, True, True, False]
    for p, limit in [(pointing, 1.), (replace(pointing, generation=[1, 2]), 2.)]:
        absent = c.map_series(s, p, *args, max_gap_s=limit)
        assert np.isnan(absent["map_power"][0, 1])
    with pytest.raises(ValueError):
        replace(pointing, time_s=[2., 1.])


def test_pointing_uses_measured_antenna_not_setpoint():
    history = PointingHistory()
    stamp = "2026-12-26T14:30:01Z"
    start = datetime.fromisoformat(stamp).timestamp()
    history.add(dict(type="pointing", version=1, session_id="run", sequence=1,
                     published_at=stamp, stream="simulation", error={},
                     antenna={"az_deg": 20., "el_deg": 34.},
                     setpoint={"az_deg": 5., "el_deg": 38.},
                     target={"name": "Sun", "doppler": {}}))
    series = c.Series(np.arange(3), np.ones(3), .05, True, 1., 100.)
    p = c.Pointing.from_antrack(series, history, start, stream="simulation", target="Sun")
    assert p.valid.tolist() == [True, True, False]
    assert p.x_deg[0] == 20. and p.y_deg[0] == 34.
    with pytest.raises(ValueError):
        c.Pointing.from_antrack(series, history, None, stream="simulation", target="Sun")
