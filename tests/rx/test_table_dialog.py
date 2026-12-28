"""Exercise the processing dialog offscreen, without opening files or hardware."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import mock_open

import pytest
from PyQt5 import QtWidgets as W

from deepspace import dialogs
from deepspace.dsp import Config, Law


TABLE = Law(table=((-3.,11.),(-1.,15.),(1.,9.),(5.,-7.)),valid_until=4.,
            source="ATA test",target="target",phase0=.75)
MODES = ["Décalage et pente","Arrêt","Fixe","Table UTC","Facteur Antrack"]


@pytest.fixture
def show(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    app = W.QApplication.instance() or W.QApplication([])
    assert app.platformName() == "offscreen"

    def run(law, inspect, frame=None):
        def interact(dialog):
            mode = dialog.findChild(W.QComboBox,"lawMode")
            offset = dialog.findChild(W.QLineEdit,"lawOffset")
            slope = dialog.findChild(W.QLineEdit,"lawSlope")
            unit = dialog.findChild(W.QComboBox,"lawUnit")
            return inspect(dialog,mode,offset,slope,unit)
        monkeypatch.setattr(W.QDialog,"exec_",interact)
        return dialogs.processing(None,Config(law=law),frame)

    yield run


def test_table_is_preserved_when_fft_changes(show):
    def edit(dialog,mode,q,slope,unit):
        assert mode.currentText() == "Table en cours"
        assert not any(w.isEnabled() for w in (q,slope,unit))
        preview = dialog.findChild(W.QLabel,"lawPreview").text()
        for value in ("ATA test","4 points","-3 à 5 s","-7 à 15 Hz"):
            assert value in preview
        dialog.findChild(W.QSpinBox,"fftSizeB").setValue(2048)
        return W.QDialog.Accepted
    result = show(TABLE,edit)
    assert result.law is TABLE and result.b.n == 2048


def test_table_is_restored_after_exploring_manual_values(show):
    def edit(dialog,mode,q,slope,unit):
        mode.setCurrentText("Décalage et pente")
        assert all(w.isEnabled() for w in (q,slope,unit))
        q.setText("invalid")
        slope.clear()
        mode.setCurrentText("Table en cours")
        assert not any(w.isEnabled() for w in (q,slope,unit))
        return W.QDialog.Accepted
    assert show(TABLE,edit).law is TABLE


@pytest.mark.parametrize("kind",["Fixe","Décalage et pente"])
@pytest.mark.parametrize("law,q0,dq",[
    (TABLE,12.,2.),
    (replace(TABLE,table=((1.,8.),(3.,7.))),8.,-.5),
    (replace(TABLE,table=((-4.,-7.),(-2.,-3.))),-7.,2.),
    (replace(TABLE,table=((0.,-1.),(4.,2.))),-1.,.75)])
def test_switch_to_manual_from_table(show,kind,law,q0,dq):
    def edit(dialog,mode,q,slope,unit):
        mode.setCurrentText(kind)
        assert q.isEnabled() and unit.isEnabled() and unit.currentText()=="Hz"
        assert slope.isEnabled() == (kind=="Décalage et pente")
        assert float(q.text()) == q0 and float(slope.text()) == dq
        return W.QDialog.Accepted
    result = show(law,edit)
    assert result.law == Law(q0,dq if kind=="Décalage et pente" else 0.)


@pytest.mark.parametrize("kind,expected",[
    ("Décalage et pente",Law(1500.,-.25)),("Fixe",Law(1500.)),("Arrêt",Law())])
def test_existing_manual_modes(show,kind,expected):
    def edit(dialog,mode,q,slope,unit):
        assert [mode.itemText(i) for i in range(mode.count())] == MODES
        assert mode.currentIndex()==0 and dialog.findChild(W.QLabel,"lawPreview") is None
        mode.setCurrentText(kind)
        q.setText("1,5")
        unit.setCurrentText("kHz")
        slope.setText("-0,25")
        return W.QDialog.Accepted
    assert show(Law(4.,3.),edit).law == expected


def test_explicit_utc_import_and_antrack(show,monkeypatch):
    from deepspace import sources_ui
    frame = SimpleNamespace(meta={"time":{"time_domain":"utc_qualified","sample_anchor":"0",
                                         "utc":"2020-01-01T00:00:00Z"}},origin=0,fs=960000)
    def select(label):
        def edit(dialog,mode,q,slope,unit):
            mode.setCurrentText(label)
            assert not any(w.isEnabled() for w in (q,slope,unit))
            return W.QDialog.Accepted
        return edit
    monkeypatch.setattr(W.QFileDialog,"getOpenFileName",lambda *args:("memory.csv",""))
    contents = "2020-01-01T00:00:00Z,5\n2020-01-01T00:00:02Z,8\n"
    monkeypatch.setattr(dialogs,"open",mock_open(read_data=contents),raising=False)
    updated = show(Law(),select("Table UTC"),frame)
    assert updated.law.table == ((0.,5.),(2.,8.)) and updated.law.source == "UTC"
    monkeypatch.setattr(sources_ui,"pointing_law",lambda f,rf:TABLE)
    assert show(Law(),select("Facteur Antrack"),frame).law is TABLE
    assert show(TABLE,lambda *args:W.QDialog.Rejected,frame) is None


def test_live_processing_preserves_grid_and_table(monkeypatch,show):
    from PyQt5.QtTest import QTest
    from deepspace.dsp import FFT
    cfg=Config(law=TABLE,a=FFT(2400,pad=3,overlap=150))
    updates=[]

    def interact(dialog):
        buttons=dialog.findChild(W.QDialogButtonBox)
        assert buttons.standardButtons()==W.QDialogButtonBox.Close
        assert not updates
        size=dialog.findChild(W.QSpinBox,"fftSizeB")
        size.setValue(1024)
        size.setValue(2048)
        QTest.qWait(250)
        assert len(updates)==1
        assert updates[-1].law is TABLE and updates[-1].a==cfg.a and updates[-1].b.n==2048
        size.setValue(4096)
        return W.QDialog.Rejected

    monkeypatch.setattr(W.QDialog,"exec_",interact)
    dialogs.processing(None,cfg,None,on_change=updates.append)
    assert [v.b.n for v in updates]==[2048,4096]

def test_live_processing_ignores_partial_input_and_recovers_cancelled_csv(monkeypatch,show):
    from PyQt5.QtTest import QTest
    from PyQt5.QtCore import Qt
    frame=SimpleNamespace(meta={"time":{"time_domain":"utc_qualified","utc":"2020-01-01T00:00:00Z"}})
    updates=[]
    monkeypatch.setattr(W.QFileDialog,"getOpenFileName",lambda *args:("",""))

    def interact(dialog):
        mode=dialog.findChild(W.QComboBox,"lawMode")
        mode.setCurrentText("Table UTC")
        assert mode.currentIndex()==0 and not updates
        size=dialog.findChild(W.QSpinBox,"fftSizeA")
        size.setValue(2048)
        q=dialog.findChild(W.QLineEdit,"lawOffset")
        q.selectAll()
        QTest.keyClicks(q,"1")
        QTest.qWait(240)
        assert not updates
        QTest.keyClicks(q,"234")
        QTest.keyClick(q,Qt.Key_Return)
        QTest.qWait(240)
        assert len(updates)==1 and updates[0].a.n==2048 and updates[0].law.q==1234
        return W.QDialog.Rejected

    monkeypatch.setattr(W.QDialog,"exec_",interact)
    dialogs.processing(None,Config(),frame,on_change=updates.append)
