"""G11, display part of G05/G07/G09. No acquisition and no application profiles."""
import os
from pathlib import Path

import numpy as np
import pytest
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W
from PyQt5.QtTest import QTest

from deepspace.dsp import FFT, Spectrum
from deepspace.model import RF, Law
from deepspace.rbw import FFTEditor, closest, parse, resolution, steps
from deepspace.views import Scope


@pytest.fixture
def scopes(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    if os.name == "nt":
        monkeypatch.setenv("QT_QPA_FONTDIR", str(Path(os.environ["SystemRoot"])/"Fonts"))
    app = W.QApplication.instance() or W.QApplication([])
    app.setStyle("Fusion")
    a, b = Scope("A"), Scope("B")
    for s, fs, n in ((a, 2.e6, 2000), (b, 2000, 1000)):
        s.set_fft(fs, FFT(n))
        s.restore({"seconds": 0.})
        s.resize(423, 300)
        s.show()
    app.processEvents()
    yield a, b
    for s in (a, b):
        s.close()
        s.deleteLater()
    app.processEvents()


def row(i=0, size=1000, fs=2000):
    hz = np.arange(-size//2, size//2)*fs/size
    values = np.full(size, 1.e-6)
    values[size//2] = .05
    return Spectrum(hz, values, i*size, (i+1)*size, i*size/fs, (i+1)*size/fs, 1.5*fs/size)


def test_native_rbw_grid_and_hop():
    a = resolution(2.e6, FFT(2000))
    assert (a.hz, a.grid, a.seconds, a.enbw) == (1000., 1000., .001, 1500.)
    cfg = closest(2.e6, FFT(2000), 500)
    fine = resolution(2.e6, cfg)
    assert (cfg.n, fine.seconds, fine.enbw) == (4000, .002, 750.)
    b = resolution(2.e6/31, FFT(1000))
    assert (b.seconds, b.grid, b.enbw) == pytest.approx((.0155, 64.516129, 96.774194))
    cfg = closest(2000, FFT(1000), 1.)
    assert (cfg.n, resolution(2000, cfg).seconds) == (2000, 1.)
    padded = resolution(2.e3, FFT(2000, pad=4, overlap=1000))
    assert (padded.hz, padded.grid, padded.enbw, padded.seconds, padded.hop) == (1., .25, 1.5, 1., .5)


@pytest.mark.parametrize("window", ["boxcar", "hann", "blackman"])
def test_periodic_normalization_and_rounding(window):
    for n in (2, 3, 4, 5, 8, 999, 3125):
        cfg = FFT(n, window=window, pad=4)
        assert resolution(12345.6, cfg).enbw == pytest.approx(cfg.grid(12345.6)[3])
    # Rounding N to the nearest integer here would incorrectly choose N = 2.
    cfg = FFT(10, window=window, pad=2)
    assert closest(100, cfg, 100/2.45) == FFT(3, window=window, pad=2)
    assert closest(100, cfg, .00005).n == 2_000_000
    assert closest(100, cfg, 50.).n == 2
    assert closest(100, FFT(20, overlap=9), 10.).overlap == 9
    for target in (0, float("nan"), 10.001, 1.e-7):
        with pytest.raises(ValueError):
            closest(100, FFT(20, overlap=9), target)
    candidates = [c.n for c, _ in steps(64000, cfg)]
    assert candidates == sorted(set(candidates), reverse=True)


def test_input_limits_and_advanced_editor(scopes):
    assert [parse(text) for text in ("100 mHz", "1,23 Hz", ".5 kHz")] == [.1, 1.23, 500]
    for malformed in ("MHz", "3 MHz", "−1", "inf", "1.22,5", "0"):
        with pytest.raises(ValueError):
            parse(malformed)
    a, _ = scopes
    dlg = FFTEditor(a.rbw, 2.e6, FFT(2000))
    dlg.rbw.setText("0,5 kHz")
    dlg.sync("rbw")
    assert dlg.fft.n == 4000 and dlg.time.text() == "0,002 s"
    dlg.time.setText("4 ms")
    dlg.sync("time")
    assert dlg.fft.n == 8000 and dlg.rbw.text() == "250 Hz"
    dlg.pad.setValue(4)
    dlg.overlap.setValue(4000)
    assert dlg.fft == FFT(8000, pad=4, overlap=4000)
    dlg.n.setValue(2000)
    assert dlg.fft is None and dlg.buttons.button(W.QDialogButtonBox.Ok) is None
    dlg.reject()
    assert a.displayed_fft == (2.e6, FFT(2000))


def test_fft_editor_continuous_readback_and_invalid_input(scopes):
    _, b = scopes
    requests = []
    def receive(fft):
        requests.append(fft)
        b.set_fft(2000, fft)
    b.fftRequested.connect(receive)
    b.rbw.edit()
    dlg = b.rbw.editor
    dlg.rbw.selectAll()
    QTest.keyClicks(dlg.rbw, "0,05 Hz")
    QTest.qWait(240)
    assert requests == [FFT(40_000)] and dlg.isVisible()
    assert dlg.rbw.hasFocus() and b.rbw.value.text() == "RBW 50 mHz"
    dlg.pad.setValue(2)
    dlg.overlap.setValue(50_000)
    QTest.qWait(240)
    assert len(requests) == 1 and dlg.fft is None
    dlg.overlap.setValue(2000)
    dlg.window.setCurrentIndex(dlg.window.findData("blackman"))
    QTest.qWait(240)
    assert requests[-1] == FFT(40_000,"blackman",2,2000)
    assert len(requests) == 2 and dlg.isVisible()
    b.set_fft(1000, FFT(500))
    assert b.rbw.editor is None


def test_keyboard_wheel_burst_cancel_and_readback(scopes):
    a, b = scopes
    commands = []
    a.fftRequested.connect(commands.append)
    b.fftRequested.connect(lambda _: pytest.fail("crossed FFT request"))
    QTest.keyClick(a.rbw, C.Qt.Key_Left)
    assert a.rbw.proposal.n == 4000 and "500 Hz" in a.rbw.value.text()
    assert "500 Hz" in a.fft_label.text()
    QTest.keyClick(a.rbw, C.Qt.Key_Escape)
    QTest.qWait(190)
    assert not commands and "1 kHz" in a.rbw.value.text()
    for _ in range(4):
        event = G.QWheelEvent(C.QPointF(), C.QPointF(), C.QPoint(), C.QPoint(0, -30),
                              C.Qt.NoButton, C.Qt.NoModifier, C.Qt.NoScrollPhase, False)
        W.QApplication.sendEvent(a.rbw.value, event)
    assert a.rbw.proposal.n == 4000
    QTest.keyClick(a.rbw, C.Qt.Key_Left)
    QTest.keyClick(a.rbw, C.Qt.Key_Left)
    assert not commands
    QTest.qWait(190)
    assert commands == [FFT(20_000)]
    a.set_fft(2.e6, FFT(2000))  # user rejected the proposal
    assert a.rbw.proposal is None and a.displayed_fft == (2.e6, FFT(2000))
    assert b.displayed_fft == (2000, FFT(1000))
    a.set_fft(1.e6, FFT(2000))
    assert a.rbw.value.text() == "RBW 500 Hz"
    a.fft_progress(3.1)
    assert "en cours" in a.fft_label.text()
    a.fft_progress(None)
    assert "ENBW 750 Hz" in a.fft_label.text()


def test_product_snapshot_and_grid_break(scopes):
    a, b = scopes
    first = row()
    a.push(row(size=2000, fs=2.e6))
    b.push(first)
    mean = np.full_like(first.psd, .01)
    meta = dict(count=1_234_567, useful_s=3.0, gaps=1, excluded=2, segment="S1")
    b.cumulative(first.hz, mean, meta)
    b.set_cumulative(True)
    b.flush()
    assert b.mode.currentText() == "Cumul B"
    assert b.displayed_product == "cumulative"
    assert "1 234 567 FFT" in b.summary.toolTip()
    assert np.allclose(b.curve.yData, -20.) and not np.allclose(b.image.image[0], -20.)
    b.freeze()
    b.set_fft(2000, FFT(2000))
    b.push(row(1, size=2000))
    b.cumulative(None, None, {})
    mean[:] = 0.
    meta["count"] = 0
    assert np.array_equal(b.displayed_cumulative[1], np.full_like(mean, .01))
    assert b.displayed_cumulative[2]["count"] == 1_234_567
    assert b.last.stop == 1000 and b.displayed_fft[1] == FFT(1000)
    assert b.rbw.value.text() == "RBW 2 Hz" and not b.rbw.isEnabled()
    b.freeze(False)
    assert b.last.stop == 4000 and b.displayed_fft[1] == FFT(2000)
    assert b.shown[0] is None and "grille" in b.shown[1].break_before
    assert b.displayed_cumulative is None and b.curve.yData is None
    b.mode.setCurrentText("Instantané")
    assert b.displayed_product == "last"
    b.mode.setCurrentText("Moyenne visuelle")
    assert b.displayed_product == "visual" and b.displayed_fft[1] == FFT(2000)


def test_compact_layout_locked_band_and_cursor_width(scopes, tmp_path):
    a, b = scopes
    a.set_band(-25000., 25000.)
    assert not a.band.movable
    gestures = []
    a.bandChanged.connect(lambda *args: gestures.append(args))
    a.set_adjust(True)
    assert a.band.movable
    a._escape_band()
    assert not a.adjust and not gestures
    for scope in (a, b):
        fs, fft = scope.displayed_fft
        scope.push(row(size=fft.n, fs=fs), RF(2.e8))
        scope.flush()
        W.QApplication.processEvents()
        assert scope.width() == 423 and scope.height() == 300
        assert min(scope.spectrum.vb.height(), scope.box.height()) >= 60
        assert scope.bar.y() >= scope.spectrum.geometry().bottom()
        assert scope.bar.geometry().bottom() <= scope.waterfall.geometry().top()
        assert scope.box.width() == scope.spectrum.vb.width()
        for widget in (scope.rbw, scope.clock, scope.lock, scope.home, scope.options, scope.speed):
            rect = C.QRect(widget.mapTo(scope, C.QPoint()), widget.size())
            assert scope.rect().contains(rect)
        scope.spectrum.setXRange(-4, 4, padding=0)
        scope._hover(scope.spectrum.vb.sceneBoundingRect().center())
        assert scope.ruler.isVisible()
        x0, x1 = scope.ruler.getRegion()
        assert x1-x0 == pytest.approx(fs/fft.n)
        scope.fit()
        assert scope.grab().save(str(tmp_path/(scope.channel+".png")))


def test_waterfall_by_count_is_independent_of_fft(scopes):
    a, _ = scopes
    choose = next(item.menu() for item in a.speed.menu().actions() if item.menu())
    next(item for item in choose.actions() if item.text() == "15 FFT").trigger()
    assert a.profile.line_ffts == 15
    for i in range(17):
        a.push(row(i, size=2000, fs=2.e6))
    a.flush()
    assert a.shown[0].count == 15 and a.shown[1].count == 2
    assert "15 FFT" in a.cadence.text()
    assert "2 FFT" in a.cadence.toolTip()
    assert a.displayed_fft == (2.e6, FFT(2000))
    a.restore({"seconds": .01})
    assert a.profile.line_ffts == 0

def test_a_retains_historical_law_without_interrupting_a_trace(scopes):
    from dataclasses import replace
    from deepspace.axes import AxisContext
    a, _ = scopes
    a.restore({"line_ffts": 2})
    first, following = Law(3120., 2.), Law(3400.)
    ctx = AxisContext(1, 0, 100.e6, None, None, None, Law())
    for i, law in enumerate((first, first, following)):
        a.push(replace(row(i, size=2000, fs=2.e6), context=ctx), RF(100.e6), law)
    a.flush()
    assert a.history.trace_count == 3 and len(a.shown) == 2
    assert a.shown[0].law == first and a.shown[1].law == following
    assert a.shown[0].q == a.shown[1].q == 0.
    assert not a.shown[1].break_before
