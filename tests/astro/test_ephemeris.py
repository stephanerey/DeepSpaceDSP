"""PS01. No station, SDR or real pulsar ephemeris is involved."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pytest
from scipy.integrate import quad

from deepspace.ephemeris import load_catalog, prepare
from deepspace.filterbank import Series
from deepspace.pulsar import Model, fold


EXAMPLE = Path(__file__).resolve().parents[2]/"docs/work/pulsar-simulation.json"


def model():
    return load_catalog(EXAMPLE)["SIM-PS01"]


def injection():
    # 256 turns, 128 samples per turn. 16 samples of dispersion at the low channel.
    samples = np.arange(32768)
    power = 1. + (samples[:, None] % 128 == [18, 34])
    return Series(power, 1., [1500., 1300.], 1./1024, start_s=7.03125,
                  mjd=61000.25, source="simulation",
                  meta={"site": "SIM-PS01", "time_domain": "utc_qualified", "uncertainty_s": 1.e-6})


def prediction_check():
    series, m, report = prepare(injection(), model())
    assert m.position == "ICRS 120.5° -12.25°" and m.synthetic
    assert report["catalog_sha256"] == sha256(EXAMPLE.read_bytes()).hexdigest()
    assert report["phase"] == "topocentric" and report["first_phase"] == .25
    assert report["apparent_period_s"] == .125 and report["phase_delay_s"] == 0.
    # Independent quadrature before and after the epoch, using signed elapsed time.
    offsets = np.array([-1000., -5., 0., 1., 31., 1000.])
    expected = [.25 + quad(lambda t: 1./(.125+1.e-8*t), 0., u)[0] for u in offsets]
    predicted = m.rotations(offsets, mjd=series.mjd, site=series.meta["site"])
    err = float(np.max(np.abs(predicted-expected)))
    assert err <= 5.e-12
    np.testing.assert_allclose(m.period_at(offsets, mjd=series.mjd, site=m.site),
                               .125 + 1.e-8*offsets, rtol=0., atol=1.e-15)
    out = fold(series, m, bins=32, subints=8)
    # First pulse arrives 18/128 turns after the .25 origin, at phase .390625.
    assert out["profile"].argmax() == 12
    assert out["halves"].argmax(axis=1).tolist() == [12, 12]
    assert out["subbands"].argmax(axis=1).tolist() == [12, 12]
    raw = fold(series, m, bins=32, subints=8, correct=False)
    assert raw["profile"].max() < out["profile"].max()
    # Seven seconds of relative clock must not be added to the first centre's MJD.
    new_clock = replace(series, start_s=0.)
    assert np.array_equal(fold(new_clock, m, 32, 8)["profile"], out["profile"])
    report.update(check="PS01", rows=len(series.power), duration_s=len(series.power)*series.dt_s,
                  clock_origin_s=series.start_s, maximum_quadrature_error_turns=err,
                  profile_peak_bin=int(out["profile"].argmax()), bins=len(out["profile"]),
                  halves_peak_bins=out["halves"].argmax(axis=1).tolist(),
                  subbands_peak_bins=out["subbands"].argmax(axis=1).tolist())
    return report


def test_injection_catalog_and_period():
    json.dumps(prediction_check(), ensure_ascii=False, allow_nan=False)


def test_reference_mhz_changes_phase_once():
    series = injection()
    m = replace(model(), pdot=0., phase_reference_mhz=1300.)
    _, _, info = prepare(series, m)
    expected_delay = 4148.808*26*(1/1500.**2 - 1/1300.**2)
    assert info["phase_delay_s"] == pytest.approx(expected_delay, abs=1.e-15)
    assert info["first_phase"] == pytest.approx((.25-expected_delay/.125) % 1., abs=1.e-14)
    out = fold(series, m, bins=32, subints=8)
    expected_peak = int((.25 + 18/128 - expected_delay/.125)*32)
    assert expected_peak == 16 and out["profile"].argmax() == expected_peak
    assert out["subbands"].argmax(axis=1).tolist() == [16, 16]


def test_date_and_site_must_come_from_data_or_operator():
    f = replace(injection(), meta={"time_domain": "file_utc"})
    with pytest.raises(ValueError, match="Site"):
        prepare(f, model(), utc_confirmed=True)
    with pytest.raises(ValueError, match="qualifié"):
        prepare(f, model(), site="SIM-PS01")
    q, m, info = prepare(f, model(), site="SIM-PS01", utc_confirmed=True)
    assert f.meta == {"time_domain": "file_utc"}
    assert info["utc_origin"] == info["site_origin"] == "operator"
    assert info["utc_uncertainty_s"] is None
    assert fold(q, m, bins=32, subints=8)["profile"].argmax() == 12
    with pytest.raises(ValueError, match="Conflit"):
        prepare(q, m, site="Autre")
    with pytest.raises(ValueError, match="autre site"):
        prepare(f, m, site="Autre", utc_confirmed=True)
    with pytest.raises(ValueError, match="absent"):
        prepare(replace(f, mjd=None), m, site=m.site, utc_confirmed=True)
    with pytest.raises(ValueError, match="qualifié"):
        prepare(replace(f, meta={"time_domain": "relative"}), m, site=m.site, utc_confirmed=True)
    with pytest.raises(ValueError, match="simulées"):
        fold(replace(q, source="capture"), m)
    with pytest.raises(ValueError, match="qualifié"):
        fold(replace(q, meta=dict(q.meta, time_domain="file_utc")), m)


def test_phase_origin_and_clock_limits():
    f, m = injection(), model()
    with pytest.raises(ValueError, match="absente"):
        prepare(f, None)
    with pytest.raises(ValueError, match="phase"):
        replace(m, phase0=None)
    with pytest.raises(ValueError, match="référence"):
        fold(f, replace(m, phase_reference_mhz=None))
    with pytest.raises(ValueError, match="validité"):
        fold(replace(f, mjd=m.valid_mjd[1]-1./86400), m)
    with pytest.raises(ValueError, match="validité"):
        prepare(replace(f, mjd=m.valid_mjd[0]), m)
    with pytest.raises(ValueError, match="validité"):
        m.rotations(0., mjd=m.valid_mjd[1], site=m.site)
    assert np.isfinite(m.rotations(0., mjd=m.valid_mjd[0], site=m.site))
    with pytest.raises(ValueError, match="Incertitude"):
        fold(replace(f, meta=dict(f.meta, uncertainty_s=-1.)), m)
    # A relative series accepts an explicit manual period only in relative mode.
    relative = replace(f, meta={}, mjd=None)
    _, _, info = prepare(relative, Model(.125, 26.))
    assert info["phase"] == "relative"
    assert info["first_phase"] == (f.start_s/.125) % 1.


@pytest.mark.parametrize("meta", [{"barycentric": True}, {"sigproc": {"pulsarcentric": 1}}])
def test_prevent_double_correction(meta):
    f = injection()
    with pytest.raises(ValueError, match="déjà corrigée"):
        fold(replace(f, meta={**f.meta, **meta}), model())


@pytest.mark.parametrize("bad", [
    {"period_s": 0.}, {"pdot": -1.}, {"phase0": 1.}, {"phase0": None}, {"dm": -1.},
    {"site": "unknown"}, {"site": "  "}, {"valid_mjd": [61001., 61002.]},
    {"valid_mjd": []}, {"epoch_mjd": None}, {"time_scale": "TDB"}, {"frame": "barycentric"},
    {"ra_deg": 360.}, {"dec_deg": -91.}, {"provenance": ""}, {"name": None},
    {"synthetic": 1}, {"phase_reference_mhz": 0.}, {"pdot": True}, {"wrong_unit": "day"},
])
def test_invalid_catalog(tmp_path, bad):
    catalog = json.loads(EXAMPLE.read_bytes())
    catalog["entries"][0].update(bad)
    path = tmp_path/"invalid.json"
    path.write_text(json.dumps(catalog), encoding="utf-8")
    with pytest.raises(ValueError):
        load_catalog(path)


def test_empty_duplicate_or_incomplete_catalog(tmp_path):
    path = tmp_path/"invalid.json"
    catalog = json.loads(EXAMPLE.read_bytes())
    item = catalog["entries"][0]
    for entries in ([], [item, item], [{k:v for k,v in item.items() if k != "phase0"}]):
        path.write_text(json.dumps(dict(catalog, entries=entries)), encoding="utf-8")
        with pytest.raises(ValueError):
            load_catalog(path)
    path.write_text('{"schema":"pulsar/1.0", "entries":[], "entries":[]}', encoding="utf-8")
    with pytest.raises(ValueError, match="dupliquée"):
        load_catalog(path)


def test_site_prediction_survives_sigproc_and_operator_fold(tmp_path):
    from deepspace.filterbank import read_fil, write_fil
    from deepspace.folding import analyse

    path = write_fil(tmp_path/"SIM-PS01.fil", injection())
    restored = read_fil(path)
    series, prediction, info = prepare(restored, model())
    data, report = analyse(series, prediction, info=info, bins=32, subints=8)
    assert report["phase"] == "topocentric"
    assert report["metadata"]["site"] == "SIM-PS01" and report["first_phase"] == .25
    assert report["model"]["catalog_sha256"] == info["catalog_sha256"]
    assert report["peak_bin"] == 12
    assert np.argmax(data["profile"]) == 12
    assert report["subband_peak_bins"] == report["halves_peak_bins"] == [12, 12]
    json.dumps(report, allow_nan=False)
