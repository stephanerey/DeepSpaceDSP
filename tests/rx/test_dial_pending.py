"""VFO A entre geste, acquittement Soapy et arrivée du premier bloc réaccordé."""
from dataclasses import replace
from decimal import Decimal
from time import monotonic

import numpy as np
import pytest
from PyQt5 import QtCore as C, QtWidgets as W
from PyQt5.QtTest import QTest

from deepspace.dsp import Config
from deepspace.dial import fmt
from deepspace.gui import Observatory, ROOT
from deepspace.model import Frame, Law, RF
from deepspace.radio import RadioLink


def wait(test):
    deadline=monotonic()+5
    while not test():
        assert monotonic()<deadline
        QTest.qWait(10)


@pytest.fixture
def console(tmp_path,monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    app=W.QApplication.instance() or W.QApplication([])
    w=Observatory(tmp_path)
    w.timer.stop()  # Piloter chaque rafraîchissement, même entre l’ACK et le premier IQ.
    w.show()
    try:
        yield w
    finally:
        w.close()
        wait(lambda:not w.isVisible() and w.pipe.done.is_set())
        w.deleteLater()
        app.processEvents()


def direct(w,rf=None):
    link=RadioLink()
    link.bind("test")
    w.rf=rf or RF(1_300_000_000,((7_100_000_000,1),))
    w.source_settings={"name":"SoapySDR"}

    def frames(pipe):
        yield Frame(np.ones(2000,np.complex64),0,2e6,w.rf.center,
                    session="test",source="SoapySDR",meta={"radio_revision":0})
        pipe.stop.wait(10)

    def ack(rev,center,error="",requested=1_300_030_000):
        link.publish(revision=rev,requested={} if not rev else {"center":requested},
                     capabilities={"frequencies":[(100e6,2e9,1)]},effective={"center":center},
                     rejected={"center":error} if error else {},error=error,
                     changed=bool(rev and not error),rounded={})

    w.start("SoapySDR",frames,Config(Law(),1000),live=True,link=link)
    ack(0,w.rf.center)
    wait(lambda:w.pipe.last is not None)
    w.tick()
    return ack


def test_title_identifies_build_and_copy(console):
    from deepspace import __version__
    assert f"DeepSpaceDSP v{__version__}" in console.windowTitle()
    assert ROOT.name in console.windowTitle()


def test_sdr_one_digit_no_reversion_or_label_flash(console):
    w=console
    ack=direct(w,RF(136_993_000))
    a=w.panels["A"]
    a.dial.change_digit(3)
    labels=(a.tag.text(),a.first.text())
    target=136_994_000
    def stable():
        assert a.dial.value==target
        assert (a.tag.text(),a.first.text())==labels
        assert a.second.text()==fmt(target)+" Hz"
    QTest.keyClick(a.dial,C.Qt.Key_Up)
    stable()
    w.tick()
    stable()
    wait(lambda:w.waiting)
    revision,patch=w.radio.take()
    assert patch=={"center":target}
    for _ in range(3):
        w.tick()
        stable()
    ack(revision,target,requested=target)
    w.tick()
    assert w.rf.center==136_993_000
    stable()
    f=w.pipe.last
    w.pipe._dispatch(replace(f,first=f.end,center=target,
                            meta={"radio_revision":revision,
                                  "radio_transition":{"old":{"center":f.center},"keep_sky":True}}))
    w.tick()
    assert not w.waiting and w.rf.center==target
    stable()


@pytest.mark.parametrize("first,second",["BA","AB"])
def test_switch_dial_during_debounce_keeps_last_digit(console,first,second):
    w=console
    direct(w)
    w.vfo[first].adjust(10)
    w.vfo[second].adjust(1000)
    for _ in range(2):
        assert w.vfo[first].value==8_400_000_000
        assert w.vfo[second].value==8_400_001_000
        w.tick()
    w.cancel_change()
    assert w.radio.take() is None


@pytest.mark.parametrize("error",["","Refus du pilote"])
def test_sdr_keeps_target_until_readback(console,error):
    w=console
    ack=direct(w)
    a,b=w.vfo.values()
    a.change_digit(4)
    assert a.value==b.value==8_400_000_000
    for i in range(1,4):
        QTest.keyClick(a,C.Qt.Key_Up)
        w.tick()
        assert a.value==8_400_000_000+i*10_000
        assert w.panels["A"].second.text()==fmt(1_300_000_000+i*10_000)+" Hz"
    wait(lambda:w.waiting)
    revision,patch=w.radio.take()
    assert patch=={"center":1_300_030_000} and w.radio.take() is None
    for _ in range(3):
        w.tick()
        assert a.value==8_400_030_000 and a.readonly
        assert w.rf.center==1_300_000_000 and b.value==8_400_000_000
    w.toggle_fi()
    assert a.value==1_300_030_000
    w.toggle_fi()
    effective=1_300_000_000 if error else 1_300_030_000.25
    ack(revision,effective,error)
    w.tick()
    if error:
        assert a.value==8_400_000_000 and not a.readonly
        assert error in w.notice.text()
    else:
        assert a.value==Decimal("8400030000.25")
        assert w.rf.center==1_300_000_000 and b.value==8_400_000_000
        f=w.pipe.last
        transition={"old":{"center":f.center},"keep_sky":True}
        w.pipe._dispatch(replace(f,first=f.end,center=effective,
                                 meta={"radio_revision":revision,"radio_transition":transition}))
        w.tick()
        assert not a.readonly and w.waiting is None
        assert w.rf.center==effective and a.value==Decimal("8400030000.25")
        assert b.value==8_400_000_000


def test_cancel_before_debounce_and_automatic_simulation(console):
    w=console
    wait(lambda:w.pipe.last is not None)
    w.tick()
    a=w.vfo["A"]
    initial=a.value
    w.modes.mode.setCurrentIndex(1)
    a.adjust(1000)
    w.tick()
    assert w.gesture and a.value==initial+1000
    w.cancel_change()
    assert a.value==initial and w.sim_pending is None
    a.adjust(1000)
    w.end_gesture()
    assert w.sim_pending is not None and a.value==initial+1000
    wait(lambda:w.pipe.last.center==w.sim_pending)
    w.tick()
    assert w.sim_pending is None and a.value==initial+1000 and not a.readonly


@pytest.mark.parametrize("control",["dial","inspector","pending_tracking"])
def test_tuning_from_137mhz_does_not_depend_on_virtual_passband(console,control):
    from deepspace.mode_analysis import DSN
    from deepspace.tracking import CONTINUOUS

    w=console
    ack=direct(w,RF(137_000_000))
    w.modes.mode.setCurrentText(DSN)
    if control=="pending_tracking":
        w.configure(replace(w.cfg,law=Law(source=CONTINUOUS)))
        w.pipe.current_law=None
    if control=="inspector":
        w.request_radio({"center":437_000_000})
    else:
        dial=w.vfo["A"]
        dial.begin()
        dial.editor.setText("437 MHz")
        dial.accept()
        wait(lambda:w.gesture is None)
    assert w.waiting, w.notice.text()
    revision,patch,keep,auto=w.radio.take(with_policy=True)
    assert patch=={"center":437_000_000} and keep
    assert auto==(control!="pending_tracking")
    assert w.vfo["A"].value==437_000_000
    assert "Hors bande" not in w.notice.text()
    ack(revision,437_000_000,requested=437_000_000)
    f=w.pipe.last
    transition={"old":{"center":f.center},"keep_sky":keep,"auto_center":auto}
    w.pipe._dispatch(replace(f,first=f.end,center=437_000_000,
                            meta={"radio_revision":revision,"radio_transition":transition}))
    w.tick()
    assert w.rf.center==437_000_000 and not w.waiting
    if control=="pending_tracking":
        assert w.cfg.law.source==CONTINUOUS
    else:
        assert w.vfo["B"].value==437_000_000 and w.cfg.law==Law()
        # Un bloc DSP ancien ne doit pas faire réapparaître la marge de l'ancien accord.
        w.pipe.current_law=Law(-300_000_000)
        w.status()
        assert w.margin=="999 kHz"
