"""M03. Reopen, resume and compare exact timestamps on a synthetic recording."""
from dataclasses import replace
import os
import re
from pathlib import Path

import numpy as np
from PyQt5 import QtGui as G, QtWidgets as W
import pyqtgraph as pg
import pytest

from deepspace.candidate import examine
from deepspace.dsp import Config, FFT
from deepspace.gui import STYLE
from deepspace.history_plot import (add_history_tabs, add_integration_history, chronology,
                                   integration_history)
from deepspace.integration import reduce_session
from deepspace.model import Frame, Law, RF
from deepspace.research_ui import plot, present
from deepspace.storage import Range, Reader, Writer


ORIGIN = 2**53 + 33
FS = 512
FIRST = ORIGIN + 4*FS
CFG = Config(Law(40., 1.), 1, FFT(128), FFT(128))


def source(qualified=True):
    rng = np.random.default_rng(20261227)
    t = np.arange(10*FS)/FS + 4.
    x = .06*(rng.normal(size=len(t))+1j*rng.normal(size=len(t)))
    iq = x + .24*np.exp(2j*np.pi*(40*t+.5*t*t))
    state = dict(session_id="antrack", target="sonde", sequence=15, stale=False, age_s=.3)
    snapshot = dict(target=dict(name="sonde"), session_id="antrack", sequence=15,
                    published_at="2026-03-01T10:00:03.700Z", error=dict(az_deg=.08, el_deg=-.22))
    clock = dict(sample_anchor=str(ORIGIN), time_domain="utc_qualified" if qualified else "relative",
                 utc="2026-03-01T10:00:00Z", uncertainty_s=.001)
    return Frame(iq.astype("complex64"), FIRST, FS, center=144.e6, origin=ORIGIN,
                 meta=dict(time=clock, quality=dict(pointing=state), antrack=snapshot))


def report(frame):
    return dict(segment_id=frame.segment, anchor=str(frame.origin), source_rate=frame.fs,
                selection=Range(frame.first, frame.end).as_json())


def session(path):
    frame = source()
    a, b = FIRST + 1280, FIRST + 1408
    with Writer(path, {"provenance": "simulation"}, rotate_bytes=8*915) as w:
        w.write(frame.slice(FIRST, a))
        w.event(a, "gap", end=str(b))
        w.write(frame.slice(b, frame.end))
        # Events are intentionally written out of time order. The Writer also
        # records the same gap from the next part using its expected index.
        w.event(FIRST+8*FS, "pointing", error=dict(az_deg=.1, el_deg=-.12))
        w.event(FIRST+FS//2, "gain", gain_db=11.5)
        w.event(FIRST+3*FS, "processing")
        w.event(FIRST+FS, "unknown_loss", product="B")
        w.event(FIRST+FS+3, "gain", segment_id="autre", gain_db=44.)
        w.event(FIRST+FS+5, "retune", epoch="2")
    return Reader(path)


def resumed(tmp_path):
    reader = session(tmp_path/"data")
    original = reduce_session(reader, CFG, tmp_path/"direct", chunk_s=2., block=157)
    cut = FIRST + 4*FS + 79
    partial = reduce_session(reader, CFG, tmp_path/"restart", chunk_s=2., block=157, interrupt_at=cut)
    assert not partial.complete and partial.cursor == cut
    again = Reader(reader.path)
    restored = reduce_session(again, CFG, tmp_path/"restart", chunk_s=2., block=157)
    assert restored.complete and restored.resumed_at == partial.durable_cursor == FIRST+4*FS
    original_h, original_data = integration_history(reader, original, original.reduce())
    h, data = integration_history(again, restored, restored.reduce())
    assert tuple(e for e in h.events if e.kind != "Reprise") == original_h.events
    for name in data:
        np.testing.assert_array_equal(data[name], original_data[name])
    return h, data


def test_resume_same_events_and_spectra(tmp_path):
    h, data = resumed(tmp_path)
    assert h.refused == ()
    assert [e.kind for e in h.events] == ["Pointage", "Gain", "Perte", "Traitement", "Reprise", "Pointage"]
    assert [h.at(e.start) for e in h.events] == [4., 4.5, 6.5, 7., 8., 12.]
    assert h.at(h.events[2].stop) == 6.75
    assert h.events[0].az == .08 and h.events[-1].el == -.12
    assert h.events[1].detail == "11.5 dB"
    assert not ((6.5 < data["time_s"]) & (data["time_s"] < 6.75)).any()
    assert data["time_s"][0] == 4.125 and data["convergence_s"][0] == 4.25
    assert np.allclose(data["raw_hz"], data["prediction_hz"]+data["residual_hz"])


def test_gain_change_and_unqualified_snapshot(tmp_path):
    x = replace(source(False), gain=5.)
    with Writer(tmp_path, {}) as w:
        w.write(x.slice(FIRST, FIRST+FS))
        w.write(replace(x.slice(FIRST+FS, x.end), gain=12.))
    h = chronology(Reader(tmp_path), report(x))
    assert [(e.kind, h.at(e.start), e.detail) for e in h.events] == [("Gain", 5., "12 dB")]
    assert "ambiguë" in h.refused[0]


def test_ambiguous_indices_refused_even_for_repeated_segment(tmp_path):
    x = source()
    with Writer(tmp_path, {}) as w:
        w.write(x)
        w.write(replace(x, epoch=2))
    r = Reader(tmp_path)
    with pytest.raises(ValueError, match="ambiguë"):
        chronology(r, report(x))


def test_an_event_needs_a_segment_if_two_epochs_overlap(tmp_path):
    x = source()
    with Writer(tmp_path, {}) as w:
        w.write(x)
        w.write(replace(x, epoch=2, segment="S2"))
        w.event(FIRST+2, "gain", gain_db=21.)
        w.event(FIRST+3, "gain", gain_db=17., segment_id="S1")
    h = chronology(Reader(tmp_path), report(x))
    assert len(h.refused) == 1 and "ambigu" in h.refused[0]
    assert [e.detail for e in h.events if e.kind == "Gain"] == ["17 dB"]


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    if os.name == "nt":
        monkeypatch.setenv("QT_QPA_FONTDIR", str(Path(os.environ["SystemRoot"])/"Fonts"))
    q = W.QApplication.instance() or W.QApplication([])
    q.setStyle("Fusion")
    if os.name == "nt":
        q.setFont(G.QFont("Segoe UI", 9))
    yield q
    q.processEvents()


def test_linked_charts_and_score(tmp_path, app):
    h, data = resumed(tmp_path)
    dlg = W.QDialog()
    dlg.resize(1000, 660)
    dlg.setStyleSheet(STYLE)
    form = W.QVBoxLayout(dlg)
    add_integration_history(form, h, data, plot)
    tabs = dlg.findChild(W.QTabWidget)
    dlg.show()
    app.processEvents()
    assert tabs.tabText(tabs.currentIndex()) == "Convergence"
    assert tabs.findChild(W.QTableView).model().rowCount() == 6
    for i in range(5):
        tabs.setCurrentIndex(i)
        app.processEvents()
        main, angles = tabs.currentWidget().findChildren(pg.PlotWidget)
        assert np.allclose(main.viewRange()[0], angles.viewRange()[0], atol=.02)
        assert np.isnan(main.listDataItems()[0].yData).sum() == 1
        assert np.array_equal(angles.listDataItems()[0].xData, [4., 12.])
        # IgnoreBounds excludes overlays from autoranging, so inspect scene children.
        paths = [p.path() for p in main.getViewBox().childGroup.childItems()
                  if isinstance(p, W.QGraphicsPathItem)]
        assert any(p.boundingRect().left() == 6.5 and p.boundingRect().right() == 6.75 for p in paths)
        if tabs.tabText(i) == "Contrôle":
            y = main.listDataItems()[1].yData
            np.testing.assert_allclose(y[np.isfinite(y)], data["zero_psd"]/data["noise_psd"]-1.)
    assert dlg.grab().save(str(tmp_path/"history.png"))
    dlg.close()
    dlg.deleteLater()


def test_saved_candidate_coordinates_and_unknowns(tmp_path, app):
    frame = source()
    settings, result, data = examine(frame, CFG, RF(frame.center, ((8544.e6, -1),)), [-1,0,1], 40.)
    with Writer(tmp_path, {}) as writer:
        writer.write(frame)
        writer.event(FIRST+FS, "gain", gain_db=7.)
        writer.event(FIRST+8*FS, "gain", gain_db=12.)  # confirmation only
    Reader(tmp_path).save_analysis(settings, result, data)
    reader = Reader(tmp_path)
    main = W.QMainWindow()
    main.setStyleSheet(STYLE)
    main.windows = []
    dlg = present(main, reader)
    tabs = dlg.findChild(W.QTabWidget)
    labels = [tabs.tabText(i) for i in range(tabs.count())]
    assert "Chronologie" in labels and "RF et FI" in labels
    tabs.setCurrentIndex(labels.index("RF et FI"))
    app.processEvents()
    traces = tabs.currentWidget().findChildren(pg.PlotWidget)[0].listDataItems()
    note = " ".join(label.text() for label in tabs.currentWidget().findChildren(W.QLabel))
    refs = {name:float(value) for name, value in re.findall(r"(RF|FI) initiale ([0-9.]+) Hz", note)}
    assert refs == {"RF": data["rf_hz"][0], "FI": data["if_hz"][0]}
    for trace, key in zip(traces, ("rf_hz", "fixed_rf_hz", "if_hz", "fixed_if_hz"), strict=True):
        np.testing.assert_array_equal(trace.xData, data["time_s"])
        # Fixed and corrected paths share the same displayed origin in each frame.
        ref = refs["RF" if key.endswith("rf_hz") else "FI"]
        np.testing.assert_array_equal(trace.yData+ref, data[key])
    model = tabs.widget(labels.index("Chronologie")).findChild(W.QTableView).model()
    assert model.rowCount() == 2  # one snapshot, only the gain inside selection
    assert dlg.grab().save(str(tmp_path/"rf.png"))
    legacy = {key:v for key,v in data.items() if key not in ("rf_hz", "if_hz", "zero_psd")}
    old = W.QTabWidget()
    add_history_tabs(old, reader, result, legacy, plot)
    item = next(old.widget(i) for i in range(old.count()) if old.tabText(i) == "RF et FI")
    assert "RF inconnue" in item.text() and "FI inconnue" in item.text()
    dlg.close()
    old.deleteLater()
    main.close()
    main.deleteLater()
