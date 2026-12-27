"""Simulated 137 MHz waterfall. No radio, source files, application or profile."""
import os
from pathlib import Path

import numpy as np
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W
from PyQt5.QtTest import QTest
import pytest

from deepspace.dsp import Config, Engine, FFT, Windows
from deepspace.model import Frame, Law
from deepspace.views import Scope


FS, N = 2_000_000, 2000


@pytest.fixture
def view(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    if os.name == "nt":
        monkeypatch.setenv("QT_QPA_FONTDIR", str(Path(os.environ["SystemRoot"])/"Fonts"))
    app = W.QApplication.instance() or W.QApplication([])
    app.setStyle("Fusion")
    scope = Scope("A")
    scope.resize(685, 775)
    scope.set_fft(FS, FFT(N))
    scope.restore(dict(history=90, trace="Moyenne", clock_mode="relative"))
    scope.show()
    app.processEvents()
    yield scope
    scope.close()
    scope.deleteLater()
    app.processEvents()


def signal(gain, start=0):
    # Identical samples per window isolate controlled amplitude changes.
    rng = np.random.default_rng(137)
    iq = .03*(rng.standard_normal(N) + 1j*rng.standard_normal(N))
    return Frame((iq*np.asarray(gain)[:, None]).ravel(), start*N, FS, center=137.e6)


def display(view, rows):
    for row in rows:
        view.push(row)
    view.flush()
    W.QApplication.processEvents()


def hover(view, i):
    view._hover(view.box.mapViewToScene(C.QPointF(0., i+.5)))
    return view.canvas.toolTip()


def pink_fraction(view, index):
    y = view.canvas.mapFromScene(view.box.mapViewToScene(C.QPointF(0., index+.5))).y()
    image = view.canvas.viewport().grab().toImage().convertToFormat(G.QImage.Format_RGB888)
    raster = np.frombuffer(image.bits().asstring(image.sizeInBytes()), dtype=np.uint8)
    raster = raster.reshape(image.height(), image.bytesPerLine())[:, :3*image.width()].reshape(image.height(), -1, 3)
    stripe = raster[round(y*image.devicePixelRatio()), image.width()//4:3*image.width()//4]
    return np.mean(np.all(np.abs(stripe.astype(int)-[255, 157, 173]) < 8, axis=-1))


def test_present_dark_fft_remains_distinct_from_missing_data(view):
    gain = np.ones(90)
    gain[85:87] = [.5, .25]
    gain[45] = 0.
    frame = signal(gain, start=37_289)
    rows = Windows(FFT(N)).feed(frame)
    before = np.stack([r.psd for r in rows])
    display(view, rows)
    assert len(view.shown) == 90 and view.box.height() > 2*len(view.shown)
    assert view.shown[85].mid == pytest.approx(37.3745)
    assert view.holes.path().isEmpty() and pink_fraction(view, 85) == 0.
    assert "Écart à la médiane" in hover(view, 85) and "-6,02 dB" in view.status.text()
    assert "FFT présente" in view.status.text() and "px par ligne" in view.canvas.toolTip()
    assert "-12,04 dB" in hover(view, 86)
    assert "nulle" in hover(view, 45) and np.isfinite(view.image.image[45]).all()
    # Vertical contraction affects pixels only. The underlying trace is unchanged.
    view.resize(460, 250)
    W.QApplication.processEvents()
    assert "Réduction verticale" in hover(view, 85)
    assert "-6,02 dB" in view.status.text()
    np.testing.assert_array_equal(before, np.stack([r.psd for r in rows]))
    np.testing.assert_allclose(view.history.mean, before.mean(axis=0))


def test_real_source_gap_and_skipped_display_windows(view):
    engine = Engine(Config(law=Law()))
    first = engine.process(signal([1., 1., 1., 1.]))[0]
    second = engine.process(signal([.01, .01], start=7))[0]
    assert second[0].gap
    display(view, first+second)
    assert view.shown[4] is None and np.isnan(view.image.image[4]).all()
    assert pink_fraction(view, 4) > .05
    assert "Rupture signalée par le traitement" in hover(view, 4)
    assert "6 000 positions IQ hors FFT" in view.canvas.toolTip()
    assert "Santé du flux" in view.canvas.toolTip()
    assert "médiane" not in hover(view, 5)  # No comparison across the gap.
    assert "1 rupture" in view.cadence.text()
    assert view.line_at(.005) is None
    view.reset()
    rows = Windows(FFT(N)).feed(signal(np.ones(6)))
    display(view, rows[:2]+rows[4:])
    assert "Intervalle absent de la vue" in hover(view, 2)
    assert "Rupture signalée" not in view.canvas.toolTip()


def test_skipped_overlap_is_not_called_lost_iq(view):
    cfg = FFT(N, overlap=N//2)
    view.set_fft(FS, cfg)
    rows = Windows(cfg).feed(signal(np.ones(3)))
    display(view, [rows[0], rows[2], rows[3]])
    assert "Fenêtre recouvrante absente" in hover(view, 1)
    assert "positions IQ hors FFT" not in view.canvas.toolTip()


def test_speed_button_selects_fifteen_fft_and_retains_full_power(view):
    opened = []

    def choose():
        menu = view.speed.menu()
        try:
            submenu = next(a for a in menu.actions() if a.menu())
            menu.setActiveAction(submenu)
            QTest.keyClick(menu, C.Qt.Key_Right)
            choices = submenu.menu()
            opened.append((menu.isVisible(), choices.isVisible()))
            choices.setActiveAction(next(a for a in choices.actions() if a.text() == "15 FFT"))
            QTest.keyClick(choices, C.Qt.Key_Return)
        finally:
            menu.close()

    C.QTimer.singleShot(10, choose)
    QTest.mouseClick(view.speed, C.Qt.LeftButton)
    assert opened == [(True, True)] and view.profile.line_ffts == 15
    cfg = FFT(N, pad=2)
    view.set_fft(FS, cfg)
    gain = np.ones(45)
    gain[16] = .25
    rows = Windows(cfg).feed(signal(gain))
    display(view, rows)
    assert [r.count for r in view.shown] == [15, 15, 15]
    assert view.shown[1].t1-view.shown[1].t0 == pytest.approx(.015)
    assert "15 FFT / ligne" in view.cadence.text()
    assert view.shown[1].power_fs == pytest.approx(view.shown[0].power_fs*(14+.25**2)/15)
    assert view.shown[1].minimum_fs == pytest.approx(view.shown[0].power_fs*.25**2)
    assert "minimum" in hover(view, 1)
    assert len(view.shown[1].values) < len(rows[0].psd)
    assert view.shown[1].power_fs == pytest.approx(
        np.mean([r.psd.sum() for r in rows[15:30]])*FS/(2*N))
    assert view.history.trace_count == 45 and view.displayed_fft == (FS, cfg)
