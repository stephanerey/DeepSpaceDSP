"""AC07 sur le domaine prescrit au §22, aucune dépendance au seuil du fichier témoin."""

import json
from xml.etree import ElementTree

import numpy as np
import pytest

from deepspace.model import Frame
from deepspace.qualification import (REFERENCE, FREQUENCIES, SLOPES, chart, compare, inject,
                                     proportion, qualify, scores)


def test_all_330_against_direct_correlation():
    rng = np.random.default_rng(952701)
    iq = (rng.normal(size=4096) + 1j*rng.normal(size=4096)) / np.sqrt(2)
    result = scores(iq[None])
    assert result.shape == (1, 2, 5, 33)
    t = np.arange(4096)/64
    for d, slope in enumerate(SLOPES):
        for i, hz in enumerate(FREQUENCIES):
            replica = np.exp(2j*np.pi*(hz*t + slope*t*t/2))
            power = np.abs((iq*replica.conj()).reshape(-1, 128).sum(axis=1))**2/128
            expect = [(power[:m].mean()-1)*np.sqrt(m) for m in (16, 32)]
            np.testing.assert_allclose(result[0, :, d, i], expect, rtol=0, atol=1e-11)
    with pytest.raises(ValueError):
        scores(iq[:-1][None])


def test_injection_retains_original_and_frequency():
    start = 2**53 + 1
    original = Frame(np.zeros(4096, "complex64"), start, 64, origin=start,
                     source="fixture", session="A")
    cn0 = -8 + 10*np.log10(.5)
    params = dict(slope_hz_s=-.01, frequency_hz=-5.5, cn0_db_hz=cn0, noise_psd=1/64)
    out = inject(original, **params)
    assert np.all(original.iq == 0) and "injection" not in original.meta
    assert out.meta["quality"]["simulated"] and out.meta["injection"]["parent_source"] == "fixture"
    assert out.source == "simulation" and not np.shares_memory(out.iq, original.iq)
    assert np.mean(abs(out.iq)**2) == pytest.approx(10**(-8/10)/128, rel=1e-6)
    sliced = inject(original.slice(start+17, original.end), **params)
    np.testing.assert_array_equal(out.iq[17:], sliced.iq)
    power = scores(out.iq[None])[0, 1]
    d, i = np.unravel_index(power.argmax(), power.shape)
    assert SLOPES[d] == -.01 and FREQUENCIES[i] == -5.5
    with pytest.raises(ValueError):
        inject(original, **dict(params, noise_psd=0))
    with pytest.raises(ValueError):
        inject(original, **dict(params, frequency_hz=-31.99))


def test_ac07_full_campaign():
    report = qualify()
    reference = json.loads(REFERENCE.read_bytes())
    assert report["hypotheses"] == 330
    assert report["passed"] and report["comparison"]["differences"] == []
    threshold = report["calibration"]["threshold"]
    assert abs(threshold-reference["calibration"]["threshold"]) < 1e-12
    assert report["validation"]["exceedances"] == reference["validation"]["exceedances"]
    validations = [report["validation"], *report["new_validations"]]
    all_sets = [report["calibration"], *validations, *report["detection"]]
    assert len(validations) >= 3
    assert len(set(s["seed"] for s in all_sets)) == len(all_sets)
    assert len(set(s["iq_sha256"] for s in all_sets)) == len(all_sets)
    for result in validations:
        assert result["threshold_frozen"] == threshold
        assert result["n"] == 10000 and result["wilson_95"][1] <= .01
        assert np.all(np.array(result["fixed_z"]) <= result["maximum_z"])
        print("AC07", result["seed"], result["exceedances"], result["wilson_95"])
    for row in report["detection"]:
        assert row["n"] == 1000
        assert row["triggered_exact_pair"]["exceedances"] <= row["triggered"]["exceedances"]
        assert row["cn0_db_hz"] == pytest.approx(row["snr_bin_db"] + 10*np.log10(.5))
    svg = ElementTree.fromstring(chart(report))
    assert len(svg.findall(".//{http://www.w3.org/2000/svg}polyline")) == 4
    report["detection"][0]["triggered"]["exceedances"] += 1
    assert compare(report)["differences"] == ["detection[0].triggered.exceedances"]


def test_wilson_endpoints():
    assert proportion(0, 1000)["wilson_95"][0] == pytest.approx(0, abs=1e-15)
    assert proportion(1000, 1000)["wilson_95"][1] == pytest.approx(1, abs=1e-15)
    with pytest.raises(ValueError):
        proportion(0, 0)
