"""Accord du SDR par les chiffres de A, avec IQ simulés et relecture du pilote."""
from threading import get_ident
from time import monotonic, sleep
from types import SimpleNamespace

import pytest
from PyQt5 import QtCore as C, QtWidgets as W
from PyQt5.QtTest import QTest

from deepspace.gui import Observatory
from deepspace.mode_analysis import DSN, EXPLORE, HI
from deepspace.storage import Reader
from test_radio_gui import Driver, api, source


def wait(w, predicate):
    deadline = monotonic() + 6
    while not predicate():
        assert monotonic() < deadline, (w.notice.text(), w.pipe.error, w.pipe.reason)
        QTest.qWait(10)


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = W.QApplication.instance() or W.QApplication([])
    w = Observatory(tmp_path)
    w.show()
    try:
        yield w
    finally:
        w.close()
        wait(w, lambda: w.pipe.done.is_set() and not w.isVisible())
        w.deleteLater()
        app.processEvents()


@pytest.fixture
def radio(window, api, monkeypatch):
    def receive(device, stream, buffers, count, timeoutUs):
        assert device.powered and device.owner == get_ident()
        sleep(.020)
        buffers[0][:40000] = .05 + .03j
        return SimpleNamespace(ret=40000, flags=0, timeNs=0)

    monkeypatch.setattr(Driver, "readStream", receive)
    w = window
    w.start_live(source())
    wait(w, lambda: w.pipe.product and w.ranges and w.vfo["A"].value == 200e6)
    assert len(api) == 1 and not api[0].writes
    return api[0]


def step(w, digit):
    dial = w.vfo["A"]
    dial.change_digit(digit)
    QTest.keyClick(dial, C.Qt.Key_Up)
    wait(w, lambda: w.gesture is None)


@pytest.mark.parametrize("mode,digit,record", [
    (DSN, 7, True),       # 200 → 210 MHz pendant une capture et un cumul B.
    (HI, 7, False),       # La mesure utilise A, indépendamment de B.
    (EXPLORE, 9, False),  # Saut direct entre deux plages annoncées par le pilote.
])
def test_large_step_reaches_sdr_and_recenters_b(window, radio, mode, digit, record):
    w = window
    w.modes.mode.setCurrentText(mode)
    w.scope["B"].mode.setCurrentText("Cumul B")
    assert w.modes.active == mode and w.pipe.keep_sky
    if record:
        path = w.begin_record()
    request = 200_000_000 + 10**digit
    actual = request + .25  # La fréquence relue diffère de la consigne.
    step(w, digit)
    assert w.waiting or radio.writes, w.notice.text()
    wait(w, lambda: not w.waiting and w.rf.center == actual)
    assert radio.writes == [(1, 0, request)]
    assert w.vfo["A"].value == w.vfo["B"].value == w.pipe.last.center == actual
    assert w.epoch_q() == 0
    wait(w, lambda: w.pipe.product and w.pipe.product.row.acquisition.rf.center == actual)
    assert any(p.row.acquisition.rf.center == 200e6 for p in w.pipe.previous)
    assert not w.pipe.reason and not w.pipe.error
    if record:
        assert w.pipe.recording
        w.halt()
        wait(w, w.pipe.done.is_set)
        event, = [e for e in Reader(path).events if e["type"] == "radio_transition"]
        assert event["rf"]["center"] == actual


def test_next_digit_after_fractional_readback_and_invalid_range(window, radio):
    w = window
    for count, request in enumerate((210_000_000, 220_000_000), start=1):
        step(w, 7)
        assert w.waiting or len(radio.writes) == count, w.notice.text()
        wait(w, lambda: not w.waiting and w.rf.center == request + .25)
    # 320 MHz est hors des deux plages du pilote, contrairement à 1 200 MHz.
    step(w, 8)
    assert not w.waiting and w.vfo["A"].value == 220_000_000.25
    assert radio.writes == [(1, 0, 210_000_000), (1, 0, 220_000_000)]


def test_guided_mode_keeps_in_band_b_on_small_step(window, radio):
    w = window
    w.modes.mode.setCurrentText(DSN)
    assert w.pipe.keep_sky
    step(w, 5)
    wait(w, lambda: not w.waiting and w.rf.center == 200_100_000.25)
    assert radio.writes == [(1, 0, 200_100_000)]
    assert w.vfo["B"].value == 200_000_000 and w.epoch_q() == -100_000.25


def test_large_simulated_step_with_doppler(window):
    w = window
    wait(w, lambda: w.pipe.product and w.vfo["A"].value == 8_400_000_000)
    w.modes.mode.setCurrentText(DSN)
    assert w.cfg.law.slope == 2 and w.pipe.keep_sky
    step(w, 7)
    assert w.sim_pending is not None or w.rf.center == 110e6, w.notice.text()
    wait(w, lambda: w.sim_pending is None and w.rf.center == 110e6)
    assert w.vfo["A"].value == 8_410_000_000 and w.radio is None
    with w.pipe.lock:
        transition = next(f for f in w.pipe.history if "simulation_transition" in f.meta)
    assert w.cfg.law.slope == 2
    assert w.cfg.law.evaluate(transition.t0)[0] == pytest.approx(0, abs=1e-7)
    wait(w, lambda: w.pipe.product and w.pipe.product.row.acquisition.rf.center == 110e6)
    assert not w.pipe.reason and not w.pipe.error
