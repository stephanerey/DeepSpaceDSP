"""Reconfiguration de la voie B sur un flux synthétique, sans pilote."""
from threading import Event
from time import monotonic

import numpy as np
import pytest
from PyQt5 import QtCore as C, QtWidgets as W
from PyQt5.QtTest import QTest

from deepspace.dsp import Config, FFT, Law
from deepspace.gui import Observatory
from deepspace.model import RF
from deepspace.timeline import simulation


@pytest.mark.parametrize("n", [2000, 40_000])
def test_live_rbw_changes_spectrum_and_waterfall(tmp_path, monkeypatch, n):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = W.QApplication.instance() or W.QApplication([])
    window = Observatory(tmp_path)
    resume = Event()

    def source(pipe):
        # Une raie à 101 Hz tombe entre deux bins à 2 Hz, puis sur un bin à 1 Hz.
        iq = simulation(fs=20_000, seconds=3+n/2000, block=40_000, tone=101, slope=0)
        yield next(iq)
        if resume.wait(8):
            yield from iq
        pipe.stop.wait(8)

    def wait(predicate):
        end = monotonic()+5
        while not predicate():
            assert monotonic() < end, (window.notice.text(), window.pipe.error)
            QTest.qWait(10)

    try:
        window.show()
        window.rf = RF(100e6)
        window.start("SoapySDR", source, Config(Law(), factor=10), live=True, realtime=False)
        a, b = window.scope.values()
        b.mode.setCurrentText("Instantané")
        pipe = window.pipe
        wait(lambda: pipe.product and a.last and b.last)
        previous, history = pipe.product, a.history
        assert not window.protected() and b.displayed_product == "last"
        assert len(b.curve.xData) == b.image.image.shape[1] == 1000
        assert b.curve.xData[1]-b.curve.xData[0] == 2
        if n == 2000:
            QTest.mouseClick(b.rbw.finer, C.Qt.LeftButton)
        else:
            b.rbw.propose(FFT(n), .05)
        wait(lambda: window.change or pipe.cfg.b.n == n)
        assert not window.change and not window.confirm.isVisible()
        assert a.history is history and pipe.cfg.a == previous.row.acquisition.cfg.a
        resume.set()
        wait(lambda: b.last and len(b.last.hz) == n)
        assert any(p is previous for p in pipe.previous)
        assert b.last.t1-b.last.t0 == pytest.approx(n/2000)
        assert pipe.product.row.enbw == pytest.approx(1.5*2000/n)
        assert np.diff(b.last.hz) == pytest.approx(2000/n)
        assert b.last.hz[np.argmax(b.last.psd)] == 101
        # Le rendu peut regrouper plusieurs bins pour les FFT longues.
        x, image = b.curve.xData, b.image.image
        assert len(x) > 1000 and image.shape[1] > 1000
        assert x[np.argmax(b.curve.yData)] == pytest.approx(101, abs=2000/len(x))
        column = np.argmax(image[-1])
        assert -1000+column*2000/image.shape[1] == pytest.approx(101, abs=2000/image.shape[1])
        assert a.history is history and not pipe.error and not pipe.counts["DSP_lost"]
    finally:
        resume.set()
        window.close()
        wait(lambda: not window.isVisible() and window.pipe.done.is_set())
        window.deleteLater()
        app.processEvents()
