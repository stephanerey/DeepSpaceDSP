"""RX V02, V05 and E01. Synthetic IQ and a virtual desktop only."""
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path

import numpy as np
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W
import pytest

from deepspace.appearance import app_icon, DisplayEditor
from deepspace.axes import AxisContext
from deepspace.displays import DockRecovery
from deepspace.dsp import Config, Engine, Spectrum
from deepspace.gui import Observatory, STYLE
from deepspace.model import Frame, Law, RF
from deepspace.views import Scope


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    if os.name == "nt":
        monkeypatch.setenv("QT_QPA_FONTDIR", str(Path(os.environ["SystemRoot"]) / "Fonts"))
    q = W.QApplication.instance() or W.QApplication([])
    q.setStyle("Fusion")
    if os.name == "nt":
        q.setFont(G.QFont("Segoe UI", 9))
    yield q
    q.processEvents()


@pytest.fixture
def b(app):
    view = Scope("B")
    view.setStyleSheet(STYLE)
    view.resize(715, 602)
    view.show()
    app.processEvents()
    yield view
    view.close()
    view.deleteLater()


def source():
    origin = 2**53 + 13
    # Anchor 50 ms into the data, with an explicit one-hour timezone.
    clock = dict(sample_anchor=str(origin + 1000), time_domain="utc_qualified",
                 clock_revision="stable", utc="2027-01-01T00:59:59.050+01:00", uncertainty_s=.001)
    t = np.arange(60000)/20000.
    iq = .2 * np.exp(2j*np.pi*(3120*t + t*t))
    return Frame(iq, origin, 20000, center=100.e6, origin=origin, meta={"time": clock})


def row(i, q=0., **kw):
    z = np.full(32, 1.e-5)
    z[16] = 1.
    return Spectrum(np.arange(-16., 16.), z, i*32, (i+1)*32, i, i+1, 1.5, q, **kw)


def test_midnight_and_rf_chain_on_actual_b(app, b, tmp_path):
    cfg = Config()
    wide, narrow, _ = Engine(cfg).process(source())
    epoch = datetime(2026, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    assert wide[0].context.utc_origin == narrow[0].context.utc_origin == epoch
    # The current centre is deliberately stale. Use the one from the data.
    chain = RF(10.e6, ((8500.e6, -1),), 1, 40.)
    b.restore({"seconds": 0., "rf_axis": True, "utc_axis": True})
    for item in narrow:
        b.push(item, chain, Law(170.))
    b.flush()
    app.processEvents()
    assert b.utc and b.frequency_axis.rf == replace(chain, center=100.e6)
    assert b.box.xInverted() and b.spectrum.vb.xInverted()
    first, last = b.shown[0], b.shown[-1]
    assert b._tick(first).startswith("23:59:59") and b._tick(last).startswith("00:00:01")
    assert "2027-01-01 UTC" in b.summary.text()
    assert first.context.uncertainty == .001 and first.law == cfg.law
    assert b.curve.xData[b.curve.yData.argmax()] == 0.
    label = b.frequency_axis.tickStrings([0], 1., .001)[0]
    assert float(label)*1.e6 == pytest.approx(8400.e6 - last.q - 40., abs=.0006)
    assert b.grab().save(str(tmp_path/'axis.png'))
    editor = DisplayEditor(b, b.profile)
    assert editor.readers["rf_axis"]() and editor.readers["utc_axis"]()
    editor.deleteLater()
    b.restore({"rf_axis": False, "utc_axis": False})
    assert not b.box.xInverted() and not b.spectrum.vb.xInverted()
    assert not b.utc and b.frequency_axis.labelText == "Résidu"
    assert np.allclose(b.image.image[0], 10*np.log10(np.maximum(narrow[0].psd, 1.e-30)))


def test_sky_plane_and_inverse_selection(app, b):
    b.restore({"seconds": 0., "rf_axis": True})
    rf, law = RF(8400.e6), Law(8., 2.)
    b.push(row(0, 9.), rf, law)
    b.push(row(1, 11.), rf, law)
    b.flush()
    app.processEvents()
    assert np.nanargmax(b.image.image[0]) == 14 and np.nanargmax(b.image.image[1]) == 16
    assert np.isnan(b.image.image[0, -1]) and np.argmax(b.shown[0].values) == 16
    picked = []
    b.selected.connect(lambda *args: picked.append(args))
    b._select(C.QPointF(-2., .5), C.QPointF(0., 1.5), True)
    assert picked == [(0., 0., 0., 2.)]
    assert "ΔRF +2 Hz" in b.status.text()
    assert np.allclose(b.marks.xData, [-2., 0.])
    b._select(C.QPointF(15., .5), C.QPointF(15., .5), True)
    assert len(picked) == 1 and "hors" in b.status.text()
    b.restore({"rf_axis": False})
    assert np.allclose(b.marks.xData, [0., 0.])
    assert np.isfinite(b.image.image).all() and np.argmax(b.image.image[0]) == 16


def test_growing_table_retains_midpoint_and_history(b):
    law = Law(table=((0., 0.), (1., 10.)), source="Antrack/continuous", target="probe")
    b.push(row(0, 5.), RF(110.e6), law)
    extended = replace(law, table=(*law.table, (2., 8.)))
    b.push(row(1, 9.), RF(110.e6), extended)
    b.flush()
    assert len(b.shown) == 1 and b.shown[0].count == 2
    assert b.shown[0].q == 10. and b.shown[0].law == extended
    b.push(row(2, 1., gap=True), RF(180.e6), Law(1.))
    b.flush()
    assert b.shown[0] is None and "accord" in b.shown[1].break_before
    assert b.shown[1].count == 1 and b.history.trace_count == 1


@pytest.mark.parametrize("changes", [dict(time_domain="unix_utc"), dict(time_domain="relative"),
                                     dict(time_domain="file_utc"), dict(utc=None),
                                     dict(utc="2027-01-01T00:00:00"), dict(sample_anchor=1.5),
                                     dict(uncertainty_s=-1)])
def test_no_fabricated_timing_or_sky(changes, b):
    frame = source()
    meta = {"time": dict(frame.meta["time"], **changes)}
    context = AxisContext.from_frame(replace(frame, meta=meta, center=None))
    b.restore({"rf_axis": True, "utc_axis": True})
    b.push(row(0, context=context), RF(900.e6))
    b.flush()
    assert not b.utc and b.frequency_axis.rf is None
    assert "UTC non qualifiée" in b.summary.text() and "RF inconnue" in b.summary.text()


def test_loss_and_epoch_even_when_frozen(b):
    context = AxisContext.from_frame(source())
    b.restore({"seconds": 0., "utc_axis": True})
    b.push(row(0, context=context))
    b.push(row(4, context=context))
    b.flush()
    assert b.shown[1] is None and b.line_at(2.) is None
    assert not b.holes.path().isEmpty()
    assert "00:00:03.000000 UTC" in b.shown[2].break_before
    assert "00:00:00.000000 UTC" in b.status.toolTip()
    b.push(row(5, context=replace(context, clock_revision="clock2")))
    b.flush()
    assert b.shown[3] is None and "horloge" in b.shown[4].break_before
    selected = []
    b.selected.connect(lambda *args: selected.append(args))
    b._select(C.QPointF(0., .5), C.QPointF(0., 4.5), True)
    assert not selected
    b.freeze()
    b.push(row(0, context=replace(context, epoch=2, utc_origin=None)))
    b.flush()
    assert b.utc and b.line_at(.5).context.epoch == 1
    b.freeze(False)
    assert not b.utc and len(b.shown) == 2 and b.shown[0] is None
    assert "époque 2" in b.shown[-1].break_before
    assert b.line_at(.5).context.epoch == 2 and b.line_at(4.5) is None


def station(desktop):
    """Use the production redock action and style without starting acquisition."""
    main = W.QMainWindow()
    main.setStyleSheet(STYLE)
    main.setWindowIcon(app_icon())
    main.resize(1200, 680)
    main.docks = []
    for key, side in (("A", C.Qt.LeftDockWidgetArea), ("B", C.Qt.RightDockWidgetArea)):
        dock = W.QDockWidget(key, main)
        dock.setObjectName(key)
        view = Scope(key)
        dock.setWidget(view)
        main.addDockWidget(side, dock)
        main.docks.append(dock)
    main.recovery = DockRecovery(main, main.docks, lambda stack: Observatory.redock(main, stack),
                                 desktop=lambda: list(desktop))
    return main


def test_dual_saved_to_single_and_hot_unplug(app, tmp_path):
    desktop = [C.QRect(0, 0, 1440, 860), C.QRect(1440, 0, 1440, 860)]
    station1 = station(desktop)
    station1.show()
    app.processEvents()
    for i, dock in enumerate(station1.docks):
        dock.setFloating(True)
        dock.setGeometry(120+i*1440, 60, 810, 640)
        dock.widget().restore({"rf_axis": True, "utc_axis": True})
    app.processEvents()
    assert all(d.isFloating() for d in station1.docks)
    assert all(rect.contains(d.frameGeometry().center()) for rect,d in zip(desktop,station1.docks))
    saved = json.loads(json.dumps(station1.recovery.topology()))
    settings = [d.widget().settings() for d in station1.docks]
    layout = station1.saveState()
    for d in station1.docks:
        d.close()
    station1.close()
    station1.deleteLater()
    app.processEvents()

    desktop.pop()
    main = station(desktop)
    assert main.restoreState(layout)
    for dock, profile in zip(main.docks, settings):
        dock.widget().restore(profile)
    assert main.recovery.restore(saved)
    main.show()
    app.processEvents()
    assert G.QFontDatabase().families()
    assert not main.windowIcon().isNull() and app.style().objectName().lower() == "fusion"
    assert not main.docks[0].geometry().intersects(main.docks[1].geometry())
    for dock in main.docks:
        assert dock.isVisible() and not dock.isFloating()
        assert desktop[0].contains(dock.mapToGlobal(dock.rect().center()))
        view = dock.widget()
        assert view.profile.utc_axis and view.profile.rf_axis
        assert "En attente" in view.summary.text()
        view.push(row(0))
        view.flush()
        assert "UTC non qualifiée" in view.summary.text()
        assert view.summary.fontMetrics().horizontalAdvance(view.summary.text()) < view.summary.width()
    assert main.grab().save(str(tmp_path/"single.png"))

    # Repeat with the removal callback while the window remains open.
    desktop.append(C.QRect(-1200, 0, 1200, 900))
    main.recovery._added(None)
    for dock in main.docks:
        dock.setFloating(True)
        dock.move(-1100, 50)
    app.processEvents()
    assert not main.recovery.restore(main.recovery.topology())
    desktop.pop()
    main.recovery._removed(None)
    app.processEvents()
    assert all(not d.isFloating() and d.isVisible() for d in main.docks)
    main.close()
    main.deleteLater()
