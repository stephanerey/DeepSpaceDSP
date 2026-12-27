"""D13 sur fond de test. Aucun fichier de station ne sert de témoin."""
from hashlib import sha256
import json
from xml.etree import ElementTree

import numpy as np
import pytest

from deepspace.model import Frame
from deepspace.recovery import campaign, _Grid
from deepspace.storage import Writer
from tools.check_recovery import fixture


def _snapshot(path):
    return {f.name: sha256(f.read_bytes()).hexdigest() for f in path.iterdir()}


def test_paired_campaign_and_frozen_threshold(tmp_path):
    source = tmp_path/"source"
    plan = fixture(source, (48, 36, 20))
    before = _snapshot(source)
    dest = tmp_path/"results"
    report = campaign(source, plan, dest)
    assert report == json.loads((dest/"report.json").read_bytes())
    frozen = json.loads((dest/"frozen.json").read_bytes())
    assert "detection" not in frozen and "validation" not in frozen
    assert report["grid"]["durations_s"] == [32., 64.] and report["grid"]["hypotheses"] == 330
    assert frozen["threshold"] == report["threshold"]
    assert report["frozen_sha256"] == sha256((dest/"frozen.json").read_bytes()).hexdigest()
    lines = [json.loads(row) for row in (dest/"trials.jsonl").read_bytes().splitlines()]
    assert len(lines) == 48 + 36 + 20*6
    threshold = np.quantile([r["z_max"] for r in lines[:48]], .995, method="higher")
    assert threshold == frozen["threshold"]
    assert report["validation"]["exceedances"] == sum(r["z_max"] > threshold for r in lines[48:84])
    assert not report["qualified"] and report["provenance"] == "simulation"
    for r in lines[84:]:
        assert r["provenance"] == "simulation"
        assert r["source_sha256"] != r["injected_sha256"]
        assert r["recovered"] == (r["triggered"] and r["chosen_pair"] == r["injected_pair"])
    for row in report["detection"]:
        events = [r for r in lines[84:] if r["cn0_db_hz"] == row["cn0_db_hz"]]
        assert len({r["source_sha256"] for r in events}) == 20
        assert row["triggered_exact_pair"]["exceedances"] == sum(r["recovered"] for r in events)
        for j, p in enumerate(row["by_duration"]):
            assert p["triggered"]["exceedances"] == sum(r["peaks"][j] > threshold for r in events)
            lo, hi = p["triggered"]["wilson_95"]
            assert 0 <= lo <= hi <= 1
    assert report["detection"][-1]["triggered"]["fraction"] > .8
    root = ElementTree.parse(dest/"recovery.svg")
    assert len(root.findall(".//{http://www.w3.org/2000/svg}polyline")) == 6
    assert campaign(source, plan, tmp_path/"new") == report
    assert before == _snapshot(source)
    with pytest.raises(ValueError, match="extérieur"):
        campaign(source, plan, source/"extra")
    with pytest.raises(ValueError, match="extérieur"):
        campaign(source, plan, dest)


@pytest.mark.parametrize("n,fs", [(128, 2000), (256, 96)])
def test_grid_measured_domain(n, fs, tmp_path):
    g = _Grid(fs, n)
    t = np.arange(32*n)/fs
    tone = np.exp(2j*np.pi*(g.freq[4]*t + g.slopes[3]*t*t/2))
    peak = g.search(tone, 1/fs)
    assert peak["chosen_pair"] == 3*33+4
    assert peak["z_max"] == pytest.approx((n-1)*np.sqrt(32), rel=1e-10)
    path = tmp_path/"input"
    report = campaign(path, fixture(path, (8, 6, 4), n, fs), tmp_path/"report")
    assert report["grid"]["enbw_hz"] == fs/n
    assert report["detection"][0]["snr_bin_db"] == pytest.approx(-15-10*np.log10(fs/n))
    assert report["grid"]["durations_s"] == [16*n/fs, 32*n/fs]


@pytest.mark.parametrize("change", [
    {"independent": False}, {"witness": ""}, {"background": "cold_sky"},
    {"session_id": "other"}, {"threshold": 5.4011}, {"levels_db_hz": [4, 4]},
    {"calibration": [["S1", "0", 8]], "validation": [["S1", "0", 12]]},
    {"injection": [["S1", "1", 1]]}, {"validation": [["S1", "9999999", 4]]},
    {"validation": [["S1", "4096", 1]]}
])
def test_control_guard_and_provenance(change, tmp_path):
    source = tmp_path/"source"
    plan = fixture(source, (3, 3, 3))
    with pytest.raises(ValueError):
        campaign(source, {**plan, **change}, tmp_path/"output")


@pytest.mark.parametrize("fault", ["copy", "gain", "mask", "support"])
def test_incompatible_capture(fault, tmp_path):
    source = tmp_path/"session"
    plan = fixture(tmp_path/"plan", (1, 1, 1))
    rng = np.random.default_rng(108)
    with Writer(source, dict(session_id=plan["session_id"], provenance="simulation")) as writer:
        x = rng.normal(size=(4096, 2)).view("complex128").ravel().astype("complex64")
        for j in range(3):
            meta = {"quality": {"clipped": 1 if j and fault == "mask" else 0}}
            if fault == "support":
                meta["radius"] = 100
            y = x if not j or fault == "copy" else x*float(1+j)
            gain = j if fault == "gain" else 0
            writer.write(Frame(y, j*4224, 64, gain=gain, meta=meta))
    with pytest.raises(ValueError):
        campaign(source, plan, tmp_path/"output")



def test_decimated_product_and_no_manufactured_sky(tmp_path):
    source = tmp_path/"F"
    plan = fixture(tmp_path/"plan", (1, 1, 1))
    plan["product"] = "F"
    stride, radius = 4, 60
    rng = np.random.default_rng(7260)
    with Writer(source, dict(session_id=plan["session_id"], provenance="simulation")) as writer:
        for j, role in enumerate(("calibration", "validation", "injection")):
            start = radius + j*(4096*stride+128)
            plan[role] = [["S1", str(start), 1]]
            iq = rng.normal(size=(4096, 2)).view("complex128").ravel().astype("complex64")
            writer.write(Frame(iq, start, 64, stream="F", meta={"radius": radius}), "F", stride)
    report = campaign(source, plan, tmp_path/"output")
    assert report["domain"]["stride"] == stride and report["domain"]["radius"] == radius
    manifest = json.loads((source/"session.json").read_bytes())
    # Tester uniquement une déclaration contradictoire de la fixture.
    manifest.update(provenance="measured", station={"id": "test"}, target={"name": "test"})
    (source/"session.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="simulation"):
        campaign(source, {**plan, "background": "cold_sky"}, tmp_path/"unreal")
