"""G08. Guided modes on synthetic inputs only. No sessions or profiles outside tmp_path."""
from dataclasses import replace
import json
from time import monotonic

import numpy as np
from PyQt5 import QtCore as C, QtWidgets as W
from PyQt5.QtTest import QTest
import pytest

from deepspace import mode_analysis as calc
from deepspace.dsp import Config,FFT
from deepspace.filterbank import Series, write_fil
from deepspace.model import Frame,RF,Law
from deepspace.modes import Modes, inline
from deepspace.pipeline import Pipeline
from deepspace.research_ui import WeightList
from deepspace.storage import Reader,Writer
from deepspace.timeline import simulation
from deepspace.tuning_ui import Tuning


class Window(Tuning,W.QMainWindow):
    def __init__(self,tmp):
        super().__init__()
        self.sessions = tmp/"sessions"
        self.sessions.mkdir()
        self.cfg = Config()
        self.mode = "Simulation"
        self.reader = self.pick = None
        self.jobs,self.errors,self.changes = [],[],[]
        self.notice = W.QLabel()
        self.setdata(next(simulation(seconds=8,block=160000)))
        self.modes = m = Modes(self,W.QLabel("Canal B"))
        root = W.QWidget()
        self.setCentralWidget(root)
        layout = W.QVBoxLayout(root)
        layout.addWidget(inline(m.mode,m.target))
        layout.addWidget(m.row)
        layout.addWidget(m.body)
        self.resize(450,480)
        self.show()

    def setdata(self,frame):
        self.rf = RF(frame.center)
        self.pipe = Pipeline(self.cfg,rf=self.rf)
        self.pipe.last = frame
        self.pipe.history.append(frame)
        self.pipe.history_start = frame.first

    def guard(self,fn):
        try:
            return fn()
        except Exception as exc:
            self.notice.setText(str(exc))
            self.errors.append(exc)

    def configure(self,cfg):
        self.changes.append(cfg)
        self.cfg = cfg


@pytest.fixture
def ui(tmp_path,monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    app = W.QApplication.instance() or W.QApplication([])
    app.setStyle("Fusion")
    w = Window(tmp_path)
    app.processEvents()
    yield w,w.modes
    for job in w.jobs:
        job.wait(10000)
    w.modes.timer.stop()
    w.close()
    w.deleteLater()
    app.processEvents()


def settle(w):
    end = monotonic()+10
    while w.jobs and monotonic()<end:
        W.QApplication.processEvents()
        C.QThread.msleep(2)
    W.QApplication.processEvents()
    assert not w.jobs
    assert not w.errors, w.errors


def run(w,m,folder=None):
    m.show_page(m.search_page)
    assert m.action.isEnabled(),m.status.text()
    m.action.click()
    settle(w)
    assert m.result_visible(),w.notice.text()
    result = m.result
    assert result.mode==m.active and result.arrays
    for idx in range(m.view.choice.count()):
        m.view.choice.setCurrentIndex(idx)
        W.QApplication.processEvents()
    m.view.choice.setCurrentIndex(0)
    if folder:
        path = result.export(folder)
        doc = json.loads((path/"mesure.json").read_text(encoding="utf-8"))
        assert doc["mode"]==m.active and doc["origin"]==result.origin
        with np.load(path/doc["arrays"],allow_pickle=False) as arrays:
            for key,expected in result.arrays.items():
                np.testing.assert_array_equal(arrays[key],expected)
        if result.mode==calc.DSN:
            assert Reader(path).results()[0]["qualification"]==result.report["qualification"]
    return result


def test_controls_profile_and_routing(ui):
    w,m = ui
    initial = w.cfg
    for mode in calc.MODES:
        m.mode.setCurrentText(mode)
        W.QApplication.processEvents()
        assert m.row.height()==31 and m.row.width()<=440
        assert m.action.isVisible() and m.action.width()>90
        assert m.uses_b()==(mode in (calc.EXPLORE,calc.DSN))
        assert m.body.widget(0) is m.scopeB
        m.target.setCurrentText("Test indépendant")
        m.duration.setText("4.25")
        m.channel()
        assert m.scopeB.isVisible()
        assert m.body.focusPolicy()==(C.Qt.NoFocus if m.uses_b() else C.Qt.TabFocus)
        m.show_page(m.search_page)
        assert m.body.focusPolicy()==C.Qt.TabFocus
    m.mode.setCurrentText(calc.DSN)
    m.target.setCurrentText("Voyager 1")
    assert not m.fields["nominal"].text()
    m.show_page("Doppler")
    assert "inconnue" in m.prediction.text()
    profile = json.loads(json.dumps(m.profile()))
    m.mode.setCurrentText(calc.FLUX)
    m.restore(profile)
    assert m.active==calc.DSN and m.duration.text()=="4.25"
    assert m.target.currentText()=="Voyager 1"
    assert not w.changes and w.cfg is initial


def test_exploration_and_residual_grid(ui,tmp_path):
    w,m = ui
    result = run(w,m,tmp_path)
    assert abs(result.report["peak_a_hz"]-3134)<12
    assert result.report["power_fs"]>0
    m.mode.setCurrentText(calc.DSN)
    m.show_page("Recherche")
    assert not m.action.isEnabled() and "seulement" in m.status.text()
    assert m.duration.text()=="20"
    m.use_available.click()
    assert float(m.duration.text())==8.
    w.cfg = replace(w.cfg,b=FFT(999,"hann",4,200))
    result = run(w,m,tmp_path)
    assert w.cfg.b==FFT(999,"hann",4,200)
    assert result.settings["processing"]["b"]==dict(n=1000,window="hann",pad=1,overlap=0)
    assert len(result.arrays["slopes"])==11 and result.arrays["slopes"][5]==0.
    assert result.report["global_p"] is None
    assert result.report["selection"]["source_end_exclusive"]==result.report["confirmation"]["used"]["source_start"]
    assert result.report["residual_hz"]==0


def test_buffer_too_short_holes_and_revision(ui):
    w,m = ui
    f = w.pipe.last
    m.mode.setCurrentText(calc.DSN)
    m.show_page("Recherche")
    m.duration.setText("0.001")
    assert not m.action.isEnabled() and "filtre" in m.status.text()
    m.duration.setText("4")
    w.cfg = replace(w.cfg,law=Law(table=((0.,3120.),(1.,3122.))))
    m.refresh()
    assert not m.action.isEnabled() and "Loi" in m.status.text()
    w.cfg = Config()
    w.pipe.history.clear()
    w.pipe.history.extend([f.slice(0,2000),f.slice(2200,f.end)])
    w.pick = dict(start=0, stop=160000,segment=f.segment)
    m.entry.setCurrentText(calc.PICK)
    with pytest.raises(ValueError,match="lacunaire"):
        m._request()
    w.pipe.history.clear()
    w.pipe.history.append(f)
    m.refresh()
    m.action.click()
    w.pipe.revision += 1
    settle(w)
    assert not m.has_result() and "écarté" in w.notice.text()
    w.mode = "Relecture B"
    m.refresh()
    assert not m.action.isEnabled()


def test_plateaux_and_echo_on_a(ui,tmp_path):
    w,m = ui
    m.mode.setCurrentText(calc.FLUX)
    result = run(w,m,tmp_path)
    assert result.report["bandwidth_hz"]==20000 and result.report["unit"]=="relative"
    assert len(m.view.zones)==3
    m.view.zones[1].setRegion((6.82,7.15))
    m.view.measure()
    assert m.result.settings["zones"][1]==[6.82,7.15]
    m.mode.setCurrentText(calc.ECHO)
    m.fields["center"].setText("3134")
    m.fields["width"].setText("50")
    result = run(w,m,tmp_path)
    assert result.report["integral"]>0 and result.report["delay_s"] is None


def test_off_validity_and_hi(ui,tmp_path):
    w,m = ui
    fs = 64000
    t = np.arange(fs*4)/fs
    rng = np.random.default_rng(42)
    data = rng.normal(0,.05,len(t))+1j*rng.normal(0,.05,len(t))
    data[fs*2:] += .1*np.exp(2j*np.pi*1000*t[fs*2:])
    f = Frame(data.astype("c8"),0,fs,calc.HI_REST,gain=12.,meta={"agc":False})
    w.setdata(f)
    m.mode.setCurrentText(calc.HI)
    m.entry.setCurrentText(calc.PICK)
    w.pick = dict(start=0,stop=fs*2,segment="S1")
    m.refresh()
    assert not m.action.isEnabled() and "OFF" in m.status.text()
    m.save_off.click()
    settle(w)
    assert "Séparer" in m.status.text()
    w.pick.update(start=fs*2,stop=fs*4)
    for invalid in (replace(f,gain=5.),replace(f,meta={"agc":True})):
        with pytest.raises(ValueError):
            calc.validate_off(m.reference,invalid,w.cfg,w.rf,fs*2,fs*4)
    m.refresh()
    result = run(w,m,tmp_path)
    assert abs(result.report["center_hz"]-calc.HI_REST-1000)<64
    assert result.report["velocity_kms"]<0


def test_echo_journal_and_sigproc_without_utc(ui,tmp_path):
    w,m = ui
    path = tmp_path/"echo.log"
    path.write_text("120000 12.0 -3 12 4 2 7 -1.5 9.0 0.1\n",encoding="utf-8")
    w.pipe.last = None
    m.mode.setCurrentText(calc.ECHO)
    m.entry.setCurrentText(calc.JOURNAL)
    m.fields["date"].setText("2026-01-02")
    m.path.setText(str(path))
    result = run(w,m,tmp_path)
    assert result.report["delay_s"] is None and "integral" not in result.report
    assert "input" not in result.settings
    x = np.ones((8192,16),dtype="f4")
    x[31::128] += .2
    path = write_fil(tmp_path/"pulsar.fil",Series(x,1.,np.arange(1500.,1484.,-1),1/1024))
    m.mode.setCurrentText(calc.PULSAR)
    m.entry.setCurrentText(calc.FIL)
    m.path.setText(str(path))
    m.fields["period"].setText("0,125")
    m.fields["dm"].setText("0")
    m.fields["bins"].setText("128")
    result = run(w,m,tmp_path)
    assert result.report["phase"]=="relative" and result.report["peak_bin"]==31
    assert "input" not in result.settings


@pytest.mark.parametrize("mode",[calc.HI,calc.PULSAR,calc.FLUX,calc.ECHO])
def test_examples_never_borrow_current_source(ui,mode):
    w,m = ui
    m.mode.setCurrentText(mode)
    m.entry.setCurrentText(calc.DEMO)
    result = run(w,m)
    assert "Démonstration" in result.origin and "input" not in result.settings
    assert result.settings["simulation"]


def test_weight_edits_are_numeric_and_exclusions_explicit(ui):
    panel = WeightList(130.,60.)
    model = panel.model
    assert model.rowCount()==3 and model.data(model.index(2,1),C.Qt.DisplayRole)=="10,0"
    assert model.setData(model.index(1,2),"0,5",C.Qt.EditRole)
    assert not model.setData(model.index(2,2),"-1",C.Qt.EditRole)
    assert model.setData(model.index(0,3),C.Qt.Checked,C.Qt.CheckStateRole)
    assert panel.values()=={1:.5,0:0.}


def test_weights_update_on_each_edit_and_reject_stale_panel(ui,monkeypatch):
    w,m = ui
    panels = []
    def show(title,editor,side):
        panels.append(editor)
        editor.show()
        return editor
    monkeypatch.setattr(w,"inspect_widget",show,raising=False)
    m.mode.setCurrentText(calc.DSN)
    m.duration.setText("8")
    m.fields["chunk"].setText("1")
    m._weight_editor()
    editor = panels[-1]
    model = editor.model
    assert editor.action.text()=="Fermer"
    assert model.setData(model.index(1,2),"0,5",C.Qt.EditRole)
    assert m.weights=={1:.5}
    assert model.setData(model.index(0,3),C.Qt.Checked,C.Qt.CheckStateRole)
    assert m.weights=={1:.5,0:0.} and not w.jobs
    editor.action.click()
    m._weight_editor()
    editor = panels[-1]
    assert editor.values()==m.weights
    m.duration.setText("6")
    assert editor.model.setData(editor.model.index(0,2),"2",C.Qt.EditRole)
    assert not m.weights and not editor.isVisible() and not w.jobs and not w.errors


def test_b_live_fields_follow_external_changes_and_ignore_programmatic_edits(ui):
    w,m = ui
    m.show_page("Avancé")
    rate, duration = m.fields["rate"],m.fields["coherent"]
    assert float(rate.text())==2000 and float(duration.text())==.5
    assert not m.body.findChild(W.QPushButton,"applyVirtualRate")
    assert not m.body.findChild(W.QPushButton,"applyModeLaw")
    rate.setText("3500")
    rate.editingFinished.emit()
    assert not w.changes
    rate.selectAll()
    QTest.keyClicks(rate,"4000")
    m.refresh()
    assert not w.changes
    QTest.keyClick(rate,C.Qt.Key_Return)
    assert w.cfg.factor==5 and w.cfg.b.n==2000 and len(w.changes)==1
    duration.selectAll()
    QTest.keyClicks(duration,"0,25")
    QTest.keyClick(duration,C.Qt.Key_Return)
    assert w.cfg.b.n==1000 and len(w.changes)==2
    w.cfg = replace(w.cfg,b=FFT(4000),law=Law(132.5))
    m.refresh()
    assert float(duration.text())==1 and "RBW 1 Hz" in m.metrics.text()
    assert m.kind.currentText()=="Fixe" and float(m.fields["q"].text())==132.5
    assert len(w.changes)==2 and not w.errors and not w.jobs
    saved = m.profile()
    saved["methods"][m.active]["fields"].update(rate="100",coherent="100",law="Pente",q="8")
    m.restore(saved)
    assert float(m.fields["rate"].text())==4000 and float(m.fields["coherent"].text())==1
    assert m.kind.currentText()=="Fixe" and len(w.changes)==2


def test_live_law_validates_user_edits_and_never_opens_table_on_restore(ui):
    w,m = ui
    m.show_page("Doppler")
    assert m.kind.currentText()=="Pente"
    QTest.keyClick(m.kind,C.Qt.Key_Up)
    assert m.kind.currentText()=="Fixe" and w.cfg.law==Law(3120.) and len(w.changes)==1
    q = m.fields["q"]
    q.selectAll()
    QTest.keyClicks(q,"3123,25")
    assert len(w.changes)==1
    QTest.keyClick(q,C.Qt.Key_Return)
    assert w.cfg.law==Law(3123.25)
    QTest.keyClick(m.kind,C.Qt.Key_Down)
    slope = m.fields["slope"]
    slope.selectAll()
    QTest.keyClicks(slope,"-0,1")
    QTest.keyClick(slope,C.Qt.Key_Return)
    assert w.cfg.law==Law(3123.25,-.1) and not w.errors
    q.selectAll()
    QTest.keyClicks(q,"99999999")
    QTest.keyClick(q,C.Qt.Key_Return)
    assert "Hors bande" in w.notice.text()
    assert w.cfg.law==Law(3123.25,-.1) and not w.jobs


def test_target_proposal_and_explicit_law_only(ui):
    w,m = ui
    m.mode.setCurrentText(calc.DSN)
    m.target.setCurrentText("Test de cible")
    m.fields["source"].setText("Générateur de test")
    m.fields["nominal"].setText(str(w.rf.sky(3120.)))
    m.fields["span"].setText("42")
    m.duration.setText("6")
    m._record_target()
    assert not w.errors
    saved = m.profile()
    m.duration.setText("7")
    m.fields["span"].setText("40")
    m.target.setCurrentText("Autre")
    assert not m.fields["nominal"].text()
    m.target.setCurrentText("Test de cible")
    assert m.duration.text()=="7" and m.fields["span"].text()=="40"
    m._suggest()
    assert m.duration.text()=="6" and m.fields["span"].text()=="42"
    assert not w.changes
    m.body.findChild(W.QPushButton,"useNominal").click()
    assert float(m.fields["q"].text())==3120
    assert len(w.changes)==1 and w.cfg.law==Law(3120.)
    m.restore(saved)
    assert w.cfg.law==Law(3120.) and len(w.changes)==1


def test_archived_rotations_and_unavailable_part(ui,tmp_path):
    w,m = ui
    f = w.pipe.last
    with Writer(w.sessions/"archive",{"provenance":"simulation"},rotate_bytes=320000) as store:
        store.write(f)
    reader = Reader(w.sessions/"archive")
    w.reader = reader
    w.mode = "Relecture A"
    last = list(reader.frames())[-1]
    w.setdata(last)
    m.mode.setCurrentText(calc.DSN)
    m.entry.setCurrentText(calc.ARCHIVE)
    m.duration.setText("8")
    assert calc.archive_tail(reader,last)==(0,f.end,f.segment)
    assert m.long_run.isEnabled()
    result = run(w,m,tmp_path)
    assert result.settings["input"]["first"]=="0"
    assert result.settings["input"]["session_id"]==reader.session
    assert "Relecture A" in result.origin
    (reader.path/reader.parts[0]["file"]).unlink()
    with pytest.raises(ValueError):
        m._request()


def test_table_vertices_with_bias_and_filter_guard(ui):
    w,m = ui
    f = w.pipe.last
    law = Law(table=((0,3100.),(4,8900.),(8,3100.)))
    calc.preflight_search(f,0,f.end,replace(w.cfg,law=law),True)
    with pytest.raises(ValueError,match="bande utile"):
        calc.preflight_search(f,0,f.end,replace(w.cfg,law=replace(law,bias=101.)),True)


def test_cycle_association_and_relative_pulsar_from_a(ui,tmp_path):
    w,m = ui
    path = tmp_path/"echo.log"
    path.write_text("120000 12.0 -3 12 4 2 7 -1.5 9.0 0.1\n",encoding="utf-8")
    m.mode.setCurrentText(calc.ECHO)
    w.pick = dict(start=120000,stop=160000,segment="S1",view="A")
    m.entry.setCurrentText(calc.ASSOCIATE)
    m.path.setText(str(path))
    assert "AAAA-MM-JJ" in m.status.text()
    m.fields["date"].setText("2026-01-02")
    m.fields["center"].setText("3134")
    m.fields["width"].setText("50")
    result = run(w,m,tmp_path)
    assert result.report["wsjt"]["iq_reference"]["start"]=="120000"
    assert result.report["delay_s"] is None
    data = np.ones((8192,16),dtype="c8")*.1
    data[31::128] *= 2
    w.setdata(Frame(data.ravel(),0,16384,100e6))
    m.mode.setCurrentText(calc.PULSAR)
    m.duration.setText("8")
    for key,value in dict(period=.125,dm=0,channels=16,bins=128).items():
        m.fields[key].setText(str(value))
    result = run(w,m,tmp_path)
    assert result.report["phase"]=="relative" and result.report["peak_bin"]==31
    assert result.settings["input"]["rate_hz"]==16384
