"""Recette commune. Qt hors écran, vraies files, vrais fichiers et aucun accès RF."""
from dataclasses import replace
from pathlib import Path
import json
from threading import Event
import time
import numpy as np
from PyQt5 import QtCore as C,QtWidgets as W
import pytest

from deepspace import astro_ui,research_ui
from deepspace.dsp import Config,Law
from deepspace.gui import Observatory
from deepspace.pipeline import Pipeline
from deepspace.storage import Reader
from deepspace.timeline import simulation


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    monkeypatch.setenv("QT_QPA_FONTDIR","C:/Windows/Fonts")
    application=W.QApplication.instance() or W.QApplication([])
    application.setStyle("Fusion")
    return application


def settle(app,window,until,limit=15):
    deadline=time.monotonic()+limit
    while not until():
        app.processEvents()
        if time.monotonic()>deadline:
            raise TimeoutError(window.notice.text())
        time.sleep(.01)
    window.tick()
    for scope in window.scope.values():
        scope.flush()
    app.processEvents()


def test_pass(app,tmp_path,monkeypatch):
    window=Observatory(tmp_path)
    window.show()
    gate=Event()
    try:
        # Parcours initial, sélection de la sous-bande, réouverture et retour inverse.
        settle(app,window,lambda:window.pipe.useful>=22)
        assert window.isVisible() and all(v.isVisible() for v in window.scope.values())
        a,b=window.scope.values()
        a.bandChanged.emit(2120+2*window.pipe.last.t0,4120+2*window.pipe.last.t0)
        assert window.cfg.factor==10 and abs(window.cfg.law.q-3120)<1
        def delayed(pipe):
            gate.wait(5)
            yield from simulation(seconds=12)
        window.start("Simulation",delayed,Config(),realtime=False)
        dest=window.begin_record()
        a.freeze(True)
        b.freeze(True)
        gate.set()
        settle(app,window,window.pipe.done.is_set)
        assert window.pipe.writer_state=="Clos" and not window.pipe.error
        assert window.pipe.useful==11.5
        captured=Reader(dest)
        assert {p["product"] for p in captured.parts}=={"A","B"}
        source=np.concatenate([f.iq for f in simulation(seconds=12)])
        np.testing.assert_array_equal(captured.extract(0,len(source)),source)
        original=window.pipe.cumulative.copy()
        window.replay(dest)
        window.pipe.speed=50
        settle(app,window,window.pipe.done.is_set)
        np.testing.assert_allclose(window.pipe.cumulative,original,rtol=1e-6,atol=0)
        assert b.last.hz[b.last.psd.argmax()]==0
        left,right=b.shown[2],b.shown[-2]
        b.selected.emit(0.,0.,left.t0,right.t1)
        f=window.selection()
        assert np.array_equal(f.iq,source[f.first:f.end])
        assert window.pick["a_hz"]==pytest.approx(3120+left.t0+right.t1)
        assert window.pick["sky_hz"]==pytest.approx(8400000000+window.pick["a_hz"],abs=.00001,rel=0)
        assert window.export()==dest
        assert len(list(dest.glob("*.png")))==1
        monkeypatch.setattr(W.QDialog,"exec_",lambda _:1)
        research_ui.run(window)
        settle(app,window,lambda:not window.jobs)
        check=Reader(dest)
        assert len(check.results())==2,window.notice.text()
        assert check.results()[-1]["confirmation"]["local_peak_hz"]==0
        assert len(list(dest.glob("results/*/measurement.csv")))==2
        assert len(list(dest.glob("results/*/data.npz")))==2
        window.configure(replace(window.cfg,law=Law(3120.,-2.)))
        window.pipe.speed=50
        settle(app,window,window.pipe.done.is_set)
        window.export()
        stored=Reader(dest)
        assert stored.analyses()[0]["processing"]["law"]["slope"]==2
        assert stored.analyses()[-1]["processing"]["law"]["slope"]==-2
        assert not np.allclose(window.pipe.cumulative,original,rtol=1e-6,atol=0)
        assert np.array_equal(stored.extract(0,len(source)),source)
        window.source_settings={"name":"SDRBridge","fs":20000}
        window.save_profiles()
        print("E2E",f.first,f.end,window.pipe.useful,"analyses",len(stored.results()))
    finally:
        gate.set()
        window.close()
    # Une réouverture des profils ne doit jamais provoquer de connexion.
    next_window=Observatory(tmp_path)
    try:
        assert next_window.mode=="Simulation" and next_window.cfg.law.slope==-2
        assert next_window.source_settings["name"]=="SDRBridge"
        assert set(p.name for p in (tmp_path/".local").glob("*.json")) >= {
            "processing.json","source.json","display.json"}
        next_window.replay(dest)
        assert next_window.cfg.law.slope==2
        dialog=research_ui.present(next_window,next_window.reader,1)
        assert dialog.isVisible()
        dialog.findChild(W.QPushButton).click()
        assert next_window.reader.session==stored.session
    finally:
        next_window.close()


def test_faults(app,tmp_path):
    def interrupted():
        yield from simulation(seconds=1)
        raise ConnectionError("Rupture injectée")
    p=Pipeline()
    p.record(tmp_path/"fault")
    p.start(interrupted())
    assert p.done.wait(10)
    r=Reader(p.path)
    assert p.state=="Dégradée" and p.error=="Rupture injectée"
    assert r.parts[0]["count"]==20000 and p.writer_state=="Clos"
    (tmp_path/".local").mkdir()
    (tmp_path/".local"/"processing.json").write_text(json.dumps({"version":4}))
    w=Observatory(tmp_path)
    try:
        assert w.cfg==Config()
        w.halt()
        assert w.pipe.done.wait(5)
    finally:
        w.close()


def test_measurement_views(app,tmp_path):
    w=Observatory(tmp_path)
    try:
        for fun in (astro_ui.continuum,astro_ui.spectroscopy,astro_ui.pulsar):
            panel=fun(w)
            app.processEvents()
            assert panel.isVisible() and panel.tabs.count()>=4
            for index in range(panel.tabs.count()):
                panel.tabs.setCurrentIndex(index)
                app.processEvents()
            panel.close()
        settle(app,w,lambda:w.pipe.useful>=22)
        b=w.scope["B"]
        b.selected.emit(0.,0.,b.shown[-10].t0,b.shown[-1].t1)
        panel=astro_ui.radiometry(w)
        panel.findChild(W.QPushButton).click()
        assert list((tmp_path/"sessions").glob("continuum-*/results/*/measurement.json"))
        panel.close()
    finally:
        w.close()

def test_products_and_off(app,tmp_path,monkeypatch):
    """Le signal, le témoin et leurs produits sont relus avec les widgets finaux."""
    from dataclasses import asdict
    from deepspace.model import RF
    w=Observatory(tmp_path)
    try:
        w.show()
        w.light_display()
        assert all(not scope.profile.fill and scope.profile.history==90 for scope in w.scope.values())
        cfg=Config()
        rf=RF(100e6,((8300e6,1),))
        for name,seed,amp in [("ON",20261226,.16),("OFF",20261227,0.)]:
            pipe=Pipeline(cfg)
            pipe.record(w.sessions/name,"AFBS",dict(provenance="simulation",
                        target={"name":name},rf=asdict(rf)))
            pipe.start(simulation(seed=seed,amplitude=amp,seconds=8,block=20000,session=name))
            assert pipe.done.wait(10) and not pipe.error
        on,off=w.sessions/"ON",w.sessions/"OFF"
        for key in ["F","B","A"]:
            w.replay(on,product=key)
            w.pipe.speed=50
            settle(app,w,w.pipe.done.is_set)
            assert w.mode=="Relecture "+key and w.scope["B"].last is not None
        monkeypatch.setattr(W.QInputDialog,"getInt",lambda *a:(1,True))
        w.saved_spectrum()
        assert w.windows[-1].isVisible()
        def with_off(dlg):
            field=next(x for x in dlg.findChildren(W.QLineEdit) if "session.json" in x.placeholderText())
            field.setText(str(off/"session.json"))
            return 1
        monkeypatch.setattr(W.QDialog,"exec_",with_off)
        research_ui.run(w)
        settle(app,w,lambda:not w.jobs)
        check=Reader(on)
        assert len(check.results())==1,w.notice.text()
        result=check.results()[0]
        assert result["off"] is not None and result["global_p"] is None
        assert result["selection"]["source_end_exclusive"]==result["confirmation"]["used"]["source_start"]
        assert not Reader(off).results()
        tabs=w.windows[-1].findChild(W.QTabWidget)
        assert tabs and "ON − OFF" in [tabs.tabText(i) for i in range(tabs.count())]
        print("E2E A/F/B, spectres et OFF",result["control_status"])
    finally:
        w.close()


def test_pulsar_site_from_file(app,tmp_path,monkeypatch):
    from deepspace.filterbank import Series, write_fil
    from deepspace.pulsar import delays
    channels=np.linspace(1500.,1300.,32)
    seconds=np.arange(4096)*.001
    phase=np.remainder(seconds[:,None]-delays(channels,26),.125)
    pulses=1.+np.exp(-.5*((phase-.05)/.003)**2)
    src=Series(pulses,1.,channels,.001,mjd=61000.25,source="simulation")
    name=write_fil(tmp_path/"pulsar.fil",src)
    catalog=Path("docs/work/pulsar-simulation.json").resolve()
    files=iter([str(name),str(catalog)])
    monkeypatch.setattr(W.QFileDialog,"getOpenFileName",lambda *a,**k:(next(files),""))
    def enter(dialog):
        next(b for b in dialog.findChildren(W.QPushButton) if "Catalogue" in b.text()).click()
        form=dialog.layout()
        for row in range(form.rowCount()):
            label=form.itemAt(row,W.QFormLayout.LabelRole)
            if label and label.widget().text().startswith("Site"):
                form.itemAt(row,W.QFormLayout.FieldRole).widget().setText("SIM-PS01")
            if label and label.widget().text().startswith("Canaux exclus"):
                form.itemAt(row,W.QFormLayout.FieldRole).widget().setText("[10]")
        dialog.findChild(W.QCheckBox).setChecked(True)
        return 1
    monkeypatch.setattr(W.QDialog,"exec_",enter)
    w=Observatory(tmp_path)
    try:
        astro_ui.fold_input(w,True)
        settle(app,w,lambda:not w.jobs)
        assert w.windows,w.notice.text()
        panel=w.windows[-1]
        assert "SIM-PS01" in panel.caption.text()
        next(b for b in panel.findChildren(W.QPushButton) if "Enregistrer" in b.text()).click()
        result=next((tmp_path/"sessions").glob("pulsar-*/repliement.json"))
        report=json.loads(result.read_text(encoding="utf-8"))
        assert report["phase"]=="topocentric" and report["masked_channels"]==[10]
        assert (result.parent/"profil.npz").exists() and (result.parent/"controle.png").exists()
        print("E2E SIGPROC",report["turns_observed"],report["phase"],report["masked_channels"])
    finally:
        w.close()
