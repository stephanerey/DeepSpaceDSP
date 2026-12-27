"""Zoom B and native bins after an FFT change. No device or profile required."""
import numpy as np
import pytest
from PyQt5 import QtCore as C, QtWidgets as W
from PyQt5.QtTest import QTest

from deepspace.dsp import FFT, Spectrum
from deepspace.model import Law, RF
from deepspace.views import Scope


@pytest.fixture
def b(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = W.QApplication.instance() or W.QApplication([])
    scope = Scope("B")
    scope.resize(700, 500)
    scope.restore({"seconds": 0.})
    scope.show()
    app.processEvents()
    yield scope
    scope.close()
    scope.deleteLater()
    app.processEvents()


def row(n=40_000, index=0, q=0.):
    hz = (np.arange(n) - n//2) * (2000/n)
    psd = np.full(n, 1.e-9)
    if n == 40_000:
        psd[22_001], psd[22_009] = 1., .01  # +100.05 Hz and +100.45 Hz
    first = index*n
    return Spectrum(hz, psd, first, first+n, first/2000, (first+n)/2000, 3000/n, q)


def raster_peaks(b, i):
    pixels = np.flatnonzero(b.image.image[i] > -50)
    return [b.image.mapToParent(C.QPointF(j+.5, i+.5)).x() for j in pixels]


@pytest.mark.parametrize("cumulative", [False, True])
def test_finer_b_keeps_zoom_and_preserves_two_peaks(b, cumulative):
    b.set_fft(2000, FFT(1000))
    b.push(row(1000))
    b.flush()
    b.box.setXRange(30, 210, padding=0)
    for n in (2000, 40_000):
        b.reset(keep_zoom=True)
        b.set_fft(2000, FFT(n))
        assert b.last is None and b.image.image is None and b.curve.xData is None
    signal = row()
    b.push(signal)
    if cumulative:
        b.cumulative(signal.hz, signal.psd*.1, {"count": 4})
        b.set_cumulative(True)
    b.flush()
    for view in (b.box, b.spectrum.vb):
        assert view.viewRange()[0] == pytest.approx((30, 210))
    peaks = b.curve.yData > -50
    assert b.curve.xData[peaks] == pytest.approx([100.05, 100.45])
    assert b.curve.yData[peaks] == pytest.approx([-10., -30.] if cumulative else [0., -20.])
    assert np.diff(b.curve.xData) == pytest.approx(.05)
    assert raster_peaks(b, -1) == pytest.approx([100.05, 100.45])
    assert "Hz/px" in b.summary.toolTip() and "Zoomez" in b.summary.toolTip()
    assert b.last is signal and b.measure(100., 100.5).startswith("Dernière FFT")
    b.fit()
    assert b.box.viewRange()[0] == pytest.approx(b._bounds())
    assert b.image.image.shape[1] <= 4096 and len(b.curve.xData) <= 16384
    # Zoom the other plot after the FFT was rendered. No new IQ arrive.
    b.spectrum.setXRange(99, 101, padding=0)
    QTest.qWait(50)
    assert raster_peaks(b, 0) == pytest.approx([100.05, 100.45])
    assert "Zoomez" not in b.summary.toolTip()
    assert len(b.curve.xData) < 50
    b.reset()  # A different channel must not inherit the zoom.
    b.push(row())
    b.flush()
    assert b.box.viewRange()[0] == pytest.approx(b._bounds())


def test_full_frame_tracks_new_bin_edges_and_rf_shifts_before_clipping(b):
    b.set_fft(2000, FFT(1000))
    b.push(row(1000))
    b.flush()
    b.reset(keep_zoom=True)
    b.set_fft(2000, FFT(40_000))
    b.restore({"rf_axis": True})
    rf, law = RF(1.3e9, ((9.7e9, -1),)), Law(-15., .5)
    b.push(row(q=-10.), rf, law)
    b.push(row(index=1), rf, law)
    b.flush()
    assert b.box.viewRange()[0] == pytest.approx((-1000.025, 999.975))
    assert b.box.xInverted()
    b.box.setXRange(90, 91, padding=0)
    b.flush()
    assert raster_peaks(b, 0) == pytest.approx([90.05, 90.45])
    assert not raster_peaks(b, 1)


def test_fine_history_is_bounded_and_only_b_keeps_fine_rows(b):
    b.restore({"history": 1024})
    for i in range(225):
        b.push(row(index=i))
    assert sum(line.values.nbytes for line in b.history.rows) <= 32 << 20
    assert len(b.history.rows) >= 180 and b.history.rows[-1].stop == 225*40_000
    a = Scope("A")
    a.push(row())
    a.flush()
    assert a.image.image.shape == (1, 2048) and len(a.curve.xData) == 16384
    a.close()
    a.deleteLater()
