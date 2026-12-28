"""G09 · production console, logical windows, focus and temporary profiles.

Physical monitor DPI and native screen hotplug require separate checks.
"""
from pathlib import Path
import os
from time import monotonic

import pytest
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W
from PyQt5.QtTest import QTest

from deepspace.gui import Observatory
from deepspace.model import Law


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    if os.name == "nt":
        monkeypatch.setenv("QT_QPA_FONTDIR", str(Path(os.environ["SystemRoot"])/"Fonts"))
    app = W.QApplication.instance() or W.QApplication([])
    app.setStyle("Fusion")
    app.setFont(G.QFont("Segoe UI", 9))
    windows = []

    def open_simulator():
        window = Observatory(home=tmp_path)
        windows.append(window)
        window.show()
        window.activateWindow()
        deadline = monotonic()+6
        while not all(scope.last for scope in window.scope.values()) and monotonic() < deadline:
            QTest.qWait(20)
        assert window.mode == "Simulation" and not window.pipe.live
        assert all(scope.last for scope in window.scope.values())
        return window

    yield open_simulator
    for window in windows:
        if window.isVisible():
            window.close()
        # La fermeture attend le dernier bloc sur un signal Qt, sans bloquer le pilote.
        deadline=monotonic()+4
        while window.isVisible() and monotonic()<deadline:
            QTest.qWait(20)
        assert not window.isVisible()
        assert window.pipe.done.is_set()
        window.deleteLater()
    app.processEvents()


def geometry(w, child):
    assert child.isVisible(), child.objectName()
    rect = C.QRect(child.mapTo(w, C.QPoint()), child.size())
    assert rect.isValid() and w.rect().contains(rect), (child.objectName(), rect)
    while child is not w:
        child = child.parentWidget()
        assert C.QRect(child.mapTo(w, C.QPoint()), child.size()).contains(rect), (child.objectName(), rect)
    return rect


def verify_console(w, width, height):
    w.resize(width, height)
    QTest.qWait(65)
    assert w.size() == C.QSize(width, height)
    assert not w.docks[0].geometry().intersects(w.docks[1].geometry())
    critical = [w.stop_btn, w.rec, w.inspect, w.adjust, w.export_button, w.modes.mode, w.modes.action,
                w.panels["A"].source, w.panels["A"].settings, w.panels["A"].convert]
    for key, s in w.scope.items():
        critical += [w.vfo[key], w.panels[key].lock, s.rbw.finer, s.rbw.value, s.rbw.wider,
                     s.fft_button, s.mode, s.lock, s.home, s.options, s.clock.icon, s.clock.button, s.speed]
        geometry(w, s.canvas)
        assert s.curve.yData is not None and s.image.image is not None
        assert s.spectrum.vb.width() == pytest.approx(s.box.width())
        for plot in (s.spectrum.vb, s.box):
            box = plot.sceneBoundingRect()
            assert box.width() >= 300 and box.height() >= 40
            assert C.QRectF(s.canvas.viewport().rect()).contains(box)
        assert s.spectrum.geometry().bottom() <= s.bar.y()
        assert s.bar.geometry().bottom() < s.waterfall.geometry().top()
        assert "RBW" in s.rbw.value.text() and "—" not in s.rbw.value.text()
        assert s.rbw.value.fontMetrics().horizontalAdvance(s.rbw.value.text()) <= s.rbw.value.width()
    placed = {}
    for control in critical:
        rect = geometry(w, control)
        for name, previous in placed.items():
            assert not rect.intersects(previous), (control.objectName(), name)
        placed[control.objectName()] = rect


def test_logical_windows_and_dock_recovery(desktop):
    w = desktop()
    for width, height in ((1390, 840), (1920, 1080), (1366, 768), (1093, 614), (911, 512)):
        verify_console(w, width, height)
    # Changing the grid preserves playback and graph geometry.
    w.playback.show()
    QTest.qWait(70)
    for control in (w.adjust, w.export_button):
        geometry(w, control)
    commands = geometry(w, w.inspect.parentWidget())
    plots = [geometry(w, s.canvas) for s in w.scope.values()]
    w.scope["B"].rbw.finer.click()
    QTest.qWait(230)
    assert w.cfg.b.n == 2000
    assert w.size() == C.QSize(911, 512)
    replay=w.playback.findChild(W.QToolButton,"playSelection")
    assert not geometry(w,w.speed).intersects(geometry(w,replay))
    assert w.adjust.isVisible() and w.export_button.isVisible()
    assert geometry(w, w.inspect.parentWidget()) == commands
    assert [geometry(w, s.canvas) for s in w.scope.values()] == plots
    for control in (w.pause, w.stop_btn, w.rec, w.adjust):
        geometry(w, control)
    for scope in w.scope.values():
        for control in (scope.rbw.value, scope.clock.icon, scope.canvas):
            geometry(w, control)
        for plot in (scope.spectrum.vb, scope.box):
            assert plot.height() >= 26
            rect = plot.sceneBoundingRect()
            assert C.QRectF(scope.canvas.viewport().rect()).contains(rect)
    w.playback.hide()
    deadline = monotonic()+4
    while w.scope["B"].last is None and monotonic()<deadline:
        QTest.qWait(20)
    assert w.scope["B"].last is not None
    w.showMinimized()
    W.QApplication.processEvents()
    w.showNormal()
    verify_console(w, 911, 512)
    for dock in w.docks:
        key = dock.objectName()
        button = w.findChild(W.QToolButton, "detach"+key)
        button.click()
        W.QApplication.processEvents()
        assert dock.isFloating()
        assert w.vfo[key].window() == dock and w.scope[key].window() == dock
        assert w.scope[key].rbw.isVisible() and w.vfo[key].isVisible()
        button.click()
        W.QApplication.processEvents()
        assert not dock.isFloating()
    w.resize(1920, 1080)
    w.redock(True)
    W.QApplication.processEvents()
    assert w.docks[0].geometry().bottom() < w.docks[1].geometry().top()
    w.redock(False)
    verify_console(w, 1390, 840)


def test_keyboard_cycle_and_pending_escape(desktop):
    w = desktop()
    w.resize(911, 512)
    w.vfo["A"].setFocus()
    visited = []
    for _ in range(90):
        widget = W.QApplication.focusWidget()
        assert widget is not None
        if visited and widget is w.vfo["A"]:
            break
        visited.append(widget.objectName())
        QTest.keyClick(widget, C.Qt.Key_Tab)
        W.QApplication.processEvents()
    assert {"vfoA", "vfoB", "rbwA", "rbwB", "clockVisibleA", "clockVisibleB",
            "inspect", "adjustB", "stopSource", "health", "scienceAction"} <= set(visited)
    a = w.scope["A"]
    previous = w.cfg
    a.rbw.setFocus()
    QTest.keyClick(a.rbw, C.Qt.Key_Left)
    assert a.rbw.proposal is not None
    QTest.keyClick(a.rbw, C.Qt.Key_Escape)
    QTest.qWait(210)
    assert a.rbw.proposal is None and w.cfg == previous
    w.adjust.setFocus()
    QTest.keyClick(w.adjust, C.Qt.Key_Space)
    assert a.adjust and not w.inspect.isChecked()
    QTest.keyClick(w.adjust, C.Qt.Key_Escape)
    assert not a.adjust and w.inspect.isChecked()


def test_restore_profile_in_new_console(desktop, tmp_path):
    w = desktop()
    a, b = w.scope.values()
    a.clock.icon.click()
    b.clock.actions["utc"].trigger()
    a.restore({"history": 125, "line_ffts": 5})
    b.mode.setCurrentText("Maximum")
    b.restore({"palette": "Aurore"})
    w.close()
    assert (tmp_path/".local"/"display.json").is_file()
    restored = desktop()
    a, b = restored.scope.values()
    assert a.profile.clock_mode == b.profile.clock_mode == "utc"
    assert not a.profile.clock_visible and b.profile.clock_visible
    assert a.profile.history == 125 and a.profile.line_ffts == 5
    assert b.profile.palette == "Aurore"
    assert b.mode.currentText() == "Maximum" and not restored.cum.isChecked()
    assert not restored.pipe.recording and not list((tmp_path/"sessions").iterdir())


def click_plot(scope, plot, x, *, double=True, shift=False):
    """Deliver real Qt mouse events at a data coordinate, including pixel rounding."""
    spectrum = plot is scope.spectrum.vb
    y = sum(plot.viewRange()[1])/2 if spectrum else len(scope.shown)//2+.5
    canvas = scope.canvas
    pos = canvas.mapFromScene(plot.mapViewToScene(C.QPointF(x, y)))
    point = plot.mapSceneToView(canvas.mapToScene(pos))
    line = scope.shown[-1] if spectrum else scope._row(point.y())
    assert line is not None, (point, y, len(scope.shown), plot.viewRange(), pos)
    instant = (scope.last.t0+scope.last.t1)/2 if spectrum else line.mid
    native = point.x() if spectrum else point.x()-scope._shift(line)
    target = canvas.viewport()
    QTest.mouseClick(target, C.Qt.LeftButton, C.Qt.ShiftModifier if shift else C.Qt.NoModifier, pos)
    if double:
        QTest.mouseDClick(target, C.Qt.LeftButton, pos=pos)
        QTest.mouseRelease(target, C.Qt.LeftButton, pos=pos)
    return native, instant


@pytest.mark.parametrize("channel,double", [("A", False), ("A", True), ("B", True)])
@pytest.mark.parametrize("waterfall", [False, True])
def test_plot_click_tunes_only_virtual_receiver(desktop, channel, double, waterfall):
    w = desktop()
    scope = w.scope[channel]
    deadline = monotonic()+4
    while len(scope.shown)<4 and monotonic()<deadline:
        QTest.qWait(20)
    assert len(scope.shown)>=4
    if channel=="B":
        scope.restore({"rf_axis": True})
        scope.flush()
    plot = scope.box if waterfall else scope.spectrum.vb
    cfg, rf, rev = w.cfg, w.rf, w.pipe.revision
    x = 4200 if channel=="A" else 156
    click_plot(scope, plot, x, double=False, shift=channel=="A")
    assert w.cfg==cfg and w.pipe.revision==rev and w.pick and w.pick["view"]==channel, (scope.status.text(), w.notice.text())
    native, t = click_plot(scope, plot, x, double=double)
    delta = native-float(cfg.law.evaluate(t)[0]) if channel=="A" else native
    assert w.pipe.revision==rev+1, w.notice.text()
    assert w.rf==rf and w.pipe.last.center==rf.center and w.radio is None
    assert w.cfg.law.bias==pytest.approx(cfg.law.bias+delta, abs=1e-6)
    assert w.cfg.law.slope==cfg.law.slope
    assert (w.cfg.a,w.cfg.b,w.cfg.factor)==(cfg.a,cfg.b,cfg.factor)


def test_click_a_honors_lock_band_and_updates_specialized_mode(desktop):
    w = desktop()
    a = w.scope["A"]
    cfg, rev = w.cfg, w.pipe.revision
    w.panels["B"].lock.setChecked(True)
    click_plot(a, a.spectrum.vb, 4100, double=False)
    assert "verrouillé" in w.notice.text()
    w.panels["B"].lock.setChecked(False)
    click_plot(a, a.spectrum.vb, 9700, double=False)
    assert "Hors bande" in w.notice.text()
    w.modes.mode.setCurrentIndex(1)
    click_plot(a, a.spectrum.vb, 4100, double=False)
    assert w.cfg!=cfg and w.pipe.revision==rev+1
    before=w.cfg.law.bias
    click_plot(a, a.spectrum.vb, 5200, double=False)
    assert w.pipe.revision==rev+2 and w.cfg.law.bias>before
    assert w.cfg.law.slope==cfg.law.slope


def test_click_a_preserves_doppler_table_and_ignores_gaps(desktop):
    from dataclasses import replace
    w = desktop()
    a = w.scope["A"]
    law = Law(table=((0., 3100.), (3600., 6700.)), source="UTC")
    w.configure(replace(w.cfg, law=law))
    rev = w.pipe.revision
    # A remains usable across a digital retune. Use the date of the selected line.
    native, t = click_plot(a, a.box, 4100, double=False)
    assert w.cfg.law.table == law.table and w.cfg.law.source == "UTC"
    assert w.cfg.law.evaluate(t)[0] == pytest.approx(native)
    assert w.pipe.revision == rev + 1
    rows = list(a.shown)
    i = len(rows)//2
    rows[i] = None
    a.shown = tuple(rows)
    pos = a.canvas.mapFromScene(a.box.mapViewToScene(C.QPointF(2300, i+.5)))
    QTest.mouseClick(a.canvas.viewport(), C.Qt.LeftButton, pos=pos)
    assert w.pipe.revision == rev + 1 and "Rupture" in a.status.text()
