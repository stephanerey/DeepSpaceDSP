"""Confirmation on the action row. Real Qt console, isolated simulator, no profiles."""
import os
from pathlib import Path
from time import monotonic

import pytest
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W
from PyQt5.QtTest import QTest

from deepspace.gui import Observatory


@pytest.fixture
def console(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    if os.name == "nt":
        monkeypatch.setenv("QT_QPA_FONTDIR", str(Path(os.environ["SystemRoot"])/"Fonts"))
    app = W.QApplication.instance() or W.QApplication([])
    app.setStyle("Fusion")
    app.setFont(G.QFont("Segoe UI", 9))
    w = Observatory(tmp_path, atelier=True)
    w.show()
    w.activateWindow()
    try:
        until = monotonic()+6
        while not all(view.last for view in w.scope.values()) and monotonic() < until:
            QTest.qWait(20)
        assert w.mode == "Simulation" and not w.pipe.live
        # Keep identical axis labels between measurements.
        w.timer.stop()
        for view in w.scope.values():
            view.flush()
            assert view.curve.yData is not None and view.image.image is not None
        yield w
    finally:
        w.close()
        until = monotonic()+4
        while w.isVisible() and monotonic() < until:
            QTest.qWait(20)
        assert w.pipe.done.is_set() and not w.isVisible()
        w.deleteLater()
        app.processEvents()


class Moves(C.QObject):
    def __init__(self, widgets):
        super().__init__()
        self.events = []
        for widget in widgets:
            widget.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() in (C.QEvent.Move, C.QEvent.Resize):
            self.events.append((obj.objectName(), event.type(), obj.geometry()))
        return False


def rect(w, obj):
    assert obj.isVisible(), obj.objectName()
    box = C.QRect(obj.mapTo(w, C.QPoint()), obj.size())
    assert box.isValid() and w.rect().contains(box)
    return box


@pytest.mark.parametrize("size", [(1390, 840), (911, 512)])
def test_one_row_for_actions_and_confirmation(console, size):
    w = console
    w.resize(*size)
    commands = w.findChild(W.QFrame, "commands")
    cancel = w.confirm.findChild(W.QToolButton, "cancelChange")
    state = w.findChild(W.QFrame, "state")
    applied = []
    for replay in (False, True):
        w.playback.setVisible(replay)
        QTest.qWait(70)
        widgets = [w.statusBar(), state, *w.indicators, *w.docks]
        widgets.extend(view.canvas for view in w.scope.values())
        if replay:
            widgets.extend((w.playback, w.pause, w.speed))
        assert w.size() == C.QSize(*size)
        area = rect(w, commands)
        assert area.height() == 38
        assert rect(w, state).top()-area.bottom()-1 == 2
        if replay:
            assert area.top()-rect(w, w.playback).bottom()-1 == 2
        else:
            assert area.top() == rect(w, commands.parentWidget().parentWidget()).top()+1
        monitor = Moves(widgets)

        def snapshot():
            plots = [plot.sceneBoundingRect() for view in w.scope.values()
                     for plot in (view.spectrum.vb, view.box)]
            return [rect(w, obj) for obj in widgets] + plots

        initial = snapshot()

        def verify(pending):
            w.status()
            QTest.qWait(20)
            assert w.playback.isVisible() == replay
            assert rect(w, w.confirm if pending else commands) == area
            assert w.confirm.isVisible() == pending and commands.isVisible() != pending
            for button in (w.inspect, w.adjust, w.annotation, w.export_button, w.notice):
                assert button.isVisible() != pending
            for item in (w.message, cancel, w.apply_change):
                assert item.isVisible() == pending
                if pending:
                    assert area.contains(rect(w, item))
            if pending:
                assert rect(w, w.message).right() < rect(w, cancel).left()
                assert rect(w, cancel).right() < rect(w, w.apply_change).left()
            assert snapshot() == initial
            assert not monitor.events

        verify(False)
        action = lambda: applied.append(replay)
        w.preview("Modifier la grille B", action)
        verify(True)
        w.preview("Conserver l’écart IQ et déplacer les deux fréquences. "*5, action, "Déplacer A et B")
        verify(True)
        assert w.message.toolTip() == w.message.text()
        QTest.mouseClick(cancel, C.Qt.LeftButton)
        verify(False)
        assert replay not in applied and "annulée" in w.notice.text()
        w.preview("Nouvelle grille B", action)
        verify(True)
        assert w.apply_change.text() == "Appliquer"
        QTest.mouseClick(w.apply_change, C.Qt.LeftButton)
        verify(False)
        assert applied.count(replay) == 1
        w.preview("Autre réglage", action)
        verify(True)
        QTest.keyClick(w.apply_change, C.Qt.Key_Escape)
        verify(False)
        assert applied.count(replay) == 1
        for widget in widgets:
            widget.removeEventFilter(monitor)
