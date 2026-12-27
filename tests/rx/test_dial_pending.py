"""VFO A entre geste, acquittement Soapy et arrivée du premier bloc réaccordé."""
from dataclasses import replace
from decimal import Decimal
from time import monotonic

import numpy as np
import pytest
from PyQt5 import QtCore as C, QtWidgets as W
from PyQt5.QtTest import QTest

from deepspace.dsp import Config
from deepspace.gui import Observatory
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


def direct(w):
    link=RadioLink()
    link.bind("test")
    w.rf=RF(1_300_000_000,((7_100_000_000,1),))
    w.source_settings={"name":"SoapySDR"}

    def frames(pipe):
        yield Frame(np.ones(2000,np.complex64),0,2e6,w.rf.center,
                    session="test",source="SoapySDR",meta={"radio_revision":0})
        pipe.stop.wait(10)

    def ack(rev,center,error=""):
        link.publish(revision=rev,requested={} if not rev else {"center":1_300_030_000},
                     capabilities={"frequencies":[(1e9,2e9,1)]},effective={"center":center},
                     rejected={"center":error} if error else {},error=error,
                     changed=bool(rev and not error),rounded={})

    w.start("SoapySDR",frames,Config(Law(),1000),live=True,link=link)
    ack(0,w.rf.center)
    wait(lambda:w.pipe.last is not None)
    w.tick()
    return ack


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


def test_preview_cancel_and_simulation(console,monkeypatch):
    w=console
    wait(lambda:w.pipe.last is not None)
    w.tick()
    a=w.vfo["A"]
    initial=a.value
    monkeypatch.setattr(w,"protected",lambda:True)
    a.adjust(1000)
    w.end_gesture()
    w.tick()
    assert w.change and a.value==initial+1000
    w.cancel_change()
    assert a.value==initial and w.sim_pending is None
    a.adjust(1000)
    w.end_gesture()
    w.accept_change()
    assert w.sim_pending is not None and a.value==initial+1000
    wait(lambda:w.pipe.last.center==w.sim_pending)
    w.tick()
    assert w.sim_pending is None and a.value==initial+1000 and not a.readonly
