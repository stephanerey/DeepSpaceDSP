"""AC03, publications synthétiques de Pointing v1. Aucune socket ni commande RF."""
from dataclasses import replace
from datetime import datetime, timezone
import json

import numpy as np
import pytest

from deepspace.aim import prediction, tuning
from deepspace.dsp import Channel, Config, Engine, FFT
from deepspace.live import associate
from deepspace.model import Frame, Law, RF
from deepspace.pipeline import Pipeline
from deepspace.storage import Reader
from deepspace.telemetry import CatalogueEntry, PointingHistory, PointingLines
from deepspace.tracking import CONTINUOUS, TrackingEngine


FS, CENTER = 1024, 2**20
UTC = datetime(2026, 12, 26, 8, tzinfo=timezone.utc).timestamp()
MODEL = Law(23.125, .125)
CFG = Config(Law(source=CONTINUOUS), 1, FFT(128), FFT(128))


def pointing(j, name="Test"):
    t = j / 8
    stamp = datetime.fromtimestamp(UTC+t, timezone.utc).isoformat()
    q = MODEL.q + MODEL.slope*t
    target = dict(name=name, object_type="Spacecraft", sequence=j,
                  sample_at=stamp, az_deg=20., el_deg=15., age_s=0.,
                  distance_km=15000., visible=True, above_horizon=True,
                  occultation={"state": "clear"}, next_event={"kind": "LOS", "at": None},
                  doppler=dict(factor=1 + q/CENTER, sample_utc=stamp,
                               radial_velocity_km_s=-299792.458*q/CENTER,
                               quality="modeled", reason=None, source="simulation"))
    return dict(type="pointing", version=1, session_id="run", sequence=j+1, stream="simulation",
                published_at=stamp, target=target, antenna=dict(az_deg=21., el_deg=15.),
                setpoint=dict(az_deg=20., el_deg=15., target_sequence=j),
                error=dict(az_deg=1., el_deg=0.), tracking_state="tracking")


def iq(j):
    t = j/8 + np.arange(128)/FS
    z = (.5 if j < 40 else .25) * np.exp(2j*np.pi*t*(23.125 + .0625*t))
    return Frame(z.astype(np.complex64), j*128, FS, CENTER,
                 meta={"time": dict(time_domain="unix_utc", sample_anchor="0", time_anchor_s=UTC),
                       "quality": {"simulated": True}})


def stream():
    # Deux publications reçues ensemble, rupture UTF-8 volontaire dans le nom.
    messages = [pointing(j) for j in (0, 4, 8)] + [pointing(j, "Écho") for j in (40, 44, 48, 52)]
    wire = "".join(json.dumps(m, ensure_ascii=False)+"\n" for m in messages).encode()
    lines = PointingLines()
    cut = wire.index(b"\xc3")+1
    history = PointingHistory()
    for msg in lines.feed(wire[:cut]) + lines.feed(wire[cut:]):
        history.add(msg)
    for j in range(53):
        target = CatalogueEntry("Test" if j < 40 else "Écho", CENTER, "simulation")
        yield associate(iq(j), history, target.record(), .002)


def test_age_publication_target_and_expiry():
    frames = list(stream())
    assert frames[7].meta["antrack"]["sequence"] == 5
    assert frames[20].meta["quality"]["pointing"]["stale"]
    assert frames[32].meta["quality"]["pointing"]["factor"] is not None
    assert frames[33].meta["quality"]["pointing"]["reason"] == "Modèle expiré"
    e = TrackingEngine(CFG)
    open_intervals = []
    for j, f in enumerate(frames):
        a, b, z = e.process(f)
        assert len(a) == 1
        if z:
            open_intervals.append((j, z.first, z.end))
            assert all(row.hz[row.psd.argmax()] == 0 for row in b)
        if j == 8:
            assert e.count == 8 and e.revision == 1
        if j == 33:
            assert e.reason == "Modèle expiré" and e.current_law is None and not e.count
        if j == 40:
            assert not e.count and e.revision == 2
    assert open_intervals == [(4, 0, 512), (8, 512, 1024), (44, 5120, 5632),
                              (48, 5632, 6144), (52, 6144, 6656)]
    assert e.count == 12 and e.current_law.target == "Écho"
    assert not e.current_law.valid(6.501) and e.pending_bytes == 128 * 8
    assert e.total.sum() * FS / 128 / e.count == pytest.approx(.25**2, abs=1e-8)


def test_record_and_replay_ac03(tmp_path):
    p = Pipeline(CFG)
    p.record(tmp_path/"observation", products="AFB", context={"provenance": "simulation"})
    frames = list(stream())
    p.start(frames)
    assert p.done.wait(10) and not p.error, p.error
    r = Reader(p.path)
    a, f, b = [list(r.frames(product, block=61)) for product in "AFB"]
    assert np.array_equal(np.concatenate([v.iq for v in frames]), np.concatenate([v.iq for v in a]))
    assert sum(x.count for x in f) == sum(x.count for x in a) == 6784
    assert sum(x.count for x in b) == 2560 and b[-1].end == 6656
    assert p.counts["bytes"] == sum(x["bytes"] for x in r.parts)
    states = [e for e in r.events if e["type"] == "tracking_status"]
    assert any(e["reason"] == "Modèle expiré" for e in states)
    assert [e["target"] for e in states if e["state"] == "tracking"] == ["Test", "Écho"]
    assert all(x.meta["law"]["source"] == CONTINUOUS for x in b)
    assert all(x.meta["model_epoch_utc_s"] == UTC for x in b)
    assert a[0].meta["antrack"]["target"]["distance_km"] == 15000
    assert a[-1].meta["antrack"]["error"]["az_deg"] == 1
    replay = Pipeline(Config.load(r.context["processing"])).start(a)
    assert replay.done.wait(10) and not replay.error, replay.error
    assert replay.useful == p.useful == 1.5
    error = np.linalg.norm(replay.cumulative-p.cumulative) / np.linalg.norm(p.cumulative)
    assert error <= 1e-12
    print("TRACKING_PROOF", json.dumps(dict(
        source="simulation · Pointing v1 fragmenté, rupture, changement de cible, rejeu",
        fs_hz=FS, samples={k:sum(item.count for item in rows) for k, rows in zip("AFB",[a,f,b])},
        last_corrected_end_exclusive=str(b[-1].end), final_useful_s=p.useful,
        last_residual_hz=float(p.latest.hz[p.latest.psd.argmax()]), replay_relative_l2=float(error),
        transitions=[{k:e[k] for k in ("sample","revision","state","target","reason")} for e in states]
    ), ensure_ascii=True))


@pytest.mark.parametrize("factor", [1, 4])
def test_continuous_phase_fir_across_rolling_anchor(factor):
    # Le pas de publication, le découpage IQ et la grille de FFT sont indépendants.
    engine = TrackingEngine(replace(CFG, factor=factor, b=FFT(137)))
    history = PointingHistory()
    target = CatalogueEntry("Test", CENTER, "simulation").record()
    corrected, raw = [], []
    for j in range(521):
        if j % 4 == 0:
            history.add(pointing(j))
        frame = associate(iq(j), history, target, 0.)
        if j < 520:
            raw.append(frame.iq)
        for start, end in [(0, 39), (39, 128)]:
            _, _, z = engine.process(frame.slice(frame.first+start, frame.first+end))
            if z:
                corrected.append(z.iq)
    assert engine.current_law.table[0][0] > 0
    reference = Channel(factor, MODEL).push(Frame(np.concatenate(raw), 0, FS, CENTER))
    error = np.max(abs(np.concatenate(corrected) - reference.iq))
    assert error < 1e-10
    print("AC03 phase", factor, "max_abs", error)


def test_clock_lost_mismatch_and_queue_bound():
    h = PointingHistory()
    h.add(pointing(0))
    target = CatalogueEntry("Test", CENTER, "simulation").record()
    unqualified = associate(iq(0), h, target)
    e = TrackingEngine(CFG, budget=64)
    assert e.process(unqualified)[0] and e.reason == "UTC IQ absent"
    assert e.process(associate(iq(1), h, {**target, "name": "Autre"}, .01))[0]
    assert "Cible" in e.reason
    assert e.process(associate(iq(2), h, target, .01))[0]
    assert "saturée" in e.reason and e.pending_bytes == 0
    h.add(pointing(4))
    # Suivi démarré alors que plusieurs points existent déjà.
    e = TrackingEngine(CFG)
    for j in range(4, 9):
        if j == 8:
            h.add(pointing(j))
        e.process(associate(iq(j), h, target, .01))
    assert e.count == 4


def test_initial_tuning_and_real_edge():
    f = Frame(np.ones(1000, complex), 0, 2000, CENTER,
              meta={"time": {"uncertainty_s": .25}, "bandwidth_hz": 1800})
    cfg = Config(Law(300, 10), 10, b=FFT(200))
    rf = RF(CENTER, sigma=-1)
    result = tuning(f, rf, cfg, lo_error=7.5, avoid_dc=10)
    assert result["margin_hz"] == -110 and result["useful_hz"] == 1800
    assert result["time_bins"] == 2.5 and result["exit_s"] == pytest.approx(49)
    assert result["advice_hz"] == CENTER - (600 - 320) and result["dc_shift"]
    assert "sortie dans 49.0 s" in prediction(f, rf, cfg, lo_error=7.5)
    assert not tuning(f, rf, cfg, avoid_dc=500)["dc_shift"]
    # Même fréquence aux bornes, sortie réelle au nœud intermédiaire.
    wave = replace(cfg, law=Law(table=((0, 0), (.25, 830.), (.5, 0))))
    clean = replace(f, meta=dict(bandwidth_hz=1800))
    v = tuning(clean, rf, wave)
    assert v["margin_hz"] == -30 and v["covered_s"] == .5
    e = Engine(wave)
    assert e.process(clean)[0] == [] and e.reason == "Hors bande"


def test_tracking_dialog(monkeypatch):
    from PyQt5 import QtWidgets as W
    from deepspace.sources_ui import tracking_dialog
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = W.QApplication.instance() or W.QApplication([])
    owner = W.QMainWindow()
    owner.cfg, owner.rf = Config(), RF(CENTER)
    owner.pipe = Pipeline(owner.cfg)
    owner.pipe.last, owner.pipe.live = next(stream()), False
    owner.configure = lambda cfg: setattr(owner, "cfg", cfg)
    dialog = tracking_dialog(owner)
    app.processEvents()
    assert "LOS" in dialog.details.toPlainText() and "simulation" in dialog.title.text()
    dialog.on.click()
    assert owner.cfg.law.source == CONTINUOUS
    dialog.freeze.setChecked(True)
    owner.pipe.last = list(stream())[-1]
    dialog.refresh()
    assert "Test" in dialog.details.toPlainText() and "Écho" in dialog.title.text()
    dialog.off.click()
    assert owner.cfg.law == Law()
    dialog.close()
    owner.close()
    app.processEvents()


def test_g05_inspection_during_continuous_tracking(monkeypatch,tmp_path):
    """Le dernier état de suivi ne remplace jamais celui d’une ligne historique."""
    from PyQt5 import QtWidgets as W
    from deepspace.gui import Observatory
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    app=W.QApplication.instance() or W.QApplication([])
    w=Observatory(tmp_path)
    frames=list(stream())
    try:
        w.rf=RF(CENTER)
        w.start("Simulation",lambda _:frames[:9],CFG,realtime=False)
        assert w.pipe.done.wait(4) and not w.pipe.error
        w.tick()
        a,b=w.scope.values()
        a.flush()
        b.flush()
        product=w.pipe.product
        law=w.pipe.current_law
        assert product.count==8 and law.target=="Test"
        line=a.shown[-1]
        w.select("A",20.,21.,line.t0,line.t1)
        w.select("A",20.,20.,line.t0,line.t1)
        w.configure(CFG)
        w.request_fft("B",FFT(256))
        assert w.cfg.b==FFT(256)
        assert w.pipe.product is product and w.pipe.current_law is law
        assert w.cfg.law.source==CONTINUOUS
        w.vfo["B"].adjust(1)
        w.end_gesture()
        assert w.cfg.law.source==CONTINUOUS and w.cfg.law.bias==1
        w.return_prediction()
        assert w.cfg.law==CFG.law
        w.start("Simulation",lambda _:frames[:34],CFG,realtime=False)
        assert w.pipe.done.wait(4)
        w.tick()
        a.flush()
        assert w.pipe.reason=="Modèle expiré" and w.pipe.product is None
        assert a.last.stop==frames[33].end
        assert w.epoch_q() is None
    finally:
        w.close()
        app.processEvents()
