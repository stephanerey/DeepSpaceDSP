"""Poste d'observation local. Seul le fil Qt touche aux widgets."""
from dataclasses import asdict,replace
from datetime import datetime
import json
from pathlib import Path
import shutil
import time
from uuid import uuid4

import numpy as np
import psutil
from PyQt5 import QtCore as C, QtWidgets as W
from . import __version__,dialogs,formats,observing
from .dsp import Config,Engine,FFT,Law
from .model import RF,Frame
from .pipeline import Pipeline
from .storage import Reader,Writer,estimate,publish
from .simulator import Simulator, NARROW, WIDE, WIDE_CONFIG, initial
from .views import Scope,app_icon
from . import console
from .tuning_ui import Tuning
from .tracking import CONTINUOUS
from .station import station_rf,legacy,displaced
from .dial import fmt,metric
from .results import Product,save_product

ROOT=Path(__file__).resolve().parents[1]
from .theme import DIALOG_STYLE

STYLE="""
QMainWindow, QDialog, QMenuBar, QStatusBar, QToolBar {background:#071522;}
QWidget {color:#dceaf4; font-family:'Segoe UI'; font-size:12px;}
QToolBar {border:none; spacing:5px; padding:4px;}
QToolBar::separator {background:#29465d; width:1px; margin:4px;}
QToolBar QToolButton, QPushButton, QComboBox, QToolButton, QSpinBox, QDoubleSpinBox, QLineEdit {
 background:#17334c; border:1px solid #29465d; border-radius:4px; padding:4px 7px; }
QToolButton:hover, QPushButton:hover, QMenu::item:selected, QMenuBar::item:selected {background:#245674;}
QToolButton:checked, QPushButton:checked {background:#146458; border-color:#74e5b9;}
QWidget:disabled {color:#748da3;}
QDockWidget, QMenu, QAbstractItemView, QPlainTextEdit, QTextEdit, QTabWidget::pane, QTabBar::tab, QToolTip {background:#102236;}
QDockWidget::title {background:#123049; color:#b6edfd; padding:7px; font-size:14px; font-weight:bold;}
QMainWindow::separator {background:#29465d; width:3px; height:3px;}
QTabBar::tab {padding:6px;}
QTabBar::tab:selected {color:#39d5e4;}
QLabel#badge {font-size:13px; font-weight:bold; padding:5px 10px; background:#473926; color:#ffcc78; border-radius:4px;}
QLabel#title {font-size:17px; font-weight:bold; padding:0 12px 0 5px; color:#39d5e4;}
QLabel#info {color:#b4cde1; padding:3px 8px;}
QLabel#notice {background:#102236; color:#74e5b9; padding:5px 10px;}
""" + console.SHEET + DIALOG_STYLE


def _playback_frames(reader, product, start, stop, block):
    """Les bornes d'archive sont dans A, les FFT travaillent au débit du produit lu."""
    for frame in reader.frames(product,start,stop,block=block):
        if product in ("F","B"):
            stride=frame.meta["stride"]
            frame=replace(frame,first=frame.first//stride,origin=frame.origin//stride)
        yield frame


class Observatory(Tuning,W.QMainWindow):
    batch=C.pyqtSignal(object)

    def __init__(self,home=ROOT,*,atelier=False):
        super().__init__()
        self.home=Path(home)
        self.sessions=self.home/'sessions'
        self.local=self.home/'.local'
        self.atelier=atelier
        if atelier:
            self.local=self.local/'atelier'
        self.sessions.mkdir(parents=True,exist_ok=True)
        self.local.mkdir(parents=True,exist_ok=True)
        location=ROOT.anchor+str(Path("…")/ROOT.name)
        self.setWindowTitle(f"DeepSpaceDSP v{__version__}   ·   Observation radio   ·   {location}")
        self.setWindowIcon(app_icon())
        self.setStyleSheet(STYLE)
        self.resize(1390,840)
        self.resize(self.size().boundedTo(W.QApplication.primaryScreen().availableSize()))
        self.source_settings={}
        self.simulator=self.sim_fs=self.sim_pending=None
        self.init_tuning()
        self.rf=RF(None)
        self.clock_panel=None
        self.fft_key=None
        self.open_generation=0
        self.closing=False
        self.reader=self.pick=self.pipe=self.saved_range=None
        self.file_stream=None
        self.mode="Simulation"
        self.cfg=Config()
        self.process=psutil.Process()
        self.process.cpu_percent()
        self.draws=0
        self.windows=[]
        self.jobs=[]
        self.scope={}
        self.docks=[]
        for key,title,area in [('A',"A    /    Entrée large bande",C.Qt.LeftDockWidgetArea),
                               ('B',"B    /    Canal traité",C.Qt.RightDockWidgetArea)]:
            dock=W.QDockWidget(title,self)
            dock.setObjectName(key)
            widget=Scope(key)
            widget.selected.connect(lambda *args,k=key:self.select(k,*args))
            widget.tuneRequested.connect(lambda *args,k=key:self.guard(lambda:self.tune_signal(k,*args)))
            self.scope[key]=widget
            self.addDockWidget(area,dock)
            self.docks.append(dock)
        self.scope["A"].bandChanged.connect(lambda low,high:self.guard(lambda:self.band(low,high)))
        self.scope["B"].restore({"seconds":0.})
        self.build()
        if not (self.local/"display.json").exists():
            C.QTimer.singleShot(0,self.redock)
        from .displays import DockRecovery
        self.recovery=DockRecovery(self,self.docks,self.redock)
        self.batch.connect(self.draw)
        self.timer=C.QTimer(self,interval=100)
        self.timer.setTimerType(C.Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        if not atelier:
            self.load_profiles()
        self.demo()
        self.timer.start()

    def guard(self,fun):
        try:
            return fun()
        except Exception as exc:
            self.warn(exc)
            if self.pipe:
                self.pipe.report(str(exc))

    def action(self,target,text,fun,check=False):
        a=target.addAction(text)
        a.setCheckable(check)
        a.triggered.connect(lambda checked:self.guard(lambda:fun(checked) if check else fun()))
        return a

    def bar(self,place=C.Qt.TopToolBarArea):
        bar=W.QToolBar()
        bar.setMovable(False)
        self.addToolBar(place,bar)
        return bar

    def build(self):
        menu=self.navigation_menu=W.QMenuBar(self)
        self.source_menu=menu.addMenu("Sources")
        self.action(self.source_menu,"Simulation",self.demo)
        self.action(self.source_menu,"Simulation large bande · 2 Méch/s",self.wide_demo)
        self.action(self.source_menu,"Ouvrir une session ou un fichier…",self.open_file)
        self.action(self.source_menu,"Récepteur, Bridge et Antrack…",self.live)
        self.action(self.source_menu,"Réglages de conversion RF…",self.conversions)
        self.action(self.source_menu,"Suivi Antrack et marge RF…",self.tracking)
        self.action(self.source_menu,"Horloge, phase et références…",self.clock_info)
        self.action(self.source_menu,"Récupérer une session interrompue…",self.recover)
        views=menu.addMenu("Affichage")
        for d in self.docks:
            views.addAction(d.toggleViewAction())
        self.action(views,"Rapatrier les vues côte à côte",self.redock)
        self.action(views,"Empiler les vues",lambda:self.redock(True))
        self.action(views,"Débit soutenu · tracés sans remplissage",self.light_display)
        self.action(views,"Sauvegarder les profils",self.save_profiles)
        self.action(views,"Restaurer les profils",self.load_profiles)
        self.action(views,"Capture PNG",self.screenshot)
        reader=menu.addMenu("Relecture")
        self.action(reader,"Dernière capture",self.last_record)
        self.action(reader,"Choisir la voie enregistrée A, F ou B…",self.open_product)
        self.action(reader,"Consulter un journal sans les IQ…",self.catalog)
        self.action(reader,"Relire un spectre enregistré…",self.saved_spectrum)
        self.action(reader,"Aller au temps…",self.jump)
        self.action(reader,"Rejouer les IQ sélectionnés",self.replay_pick)
        self.loop=self.action(reader,"Boucler sur la sélection",lambda _:None,True)
        self.action(reader,"Suivre la pente dessinée",self.fit_law)
        self.action(reader,"Exporter la sélection en WAV IQ…",self.wav)
        self.action(reader,"Exporter la sélection en SigMF…",self.sigmf)
        results=menu.addMenu("Résultats")
        self.action(results,"Annoter…",self.note)
        self.action(results,"Exporter le produit affiché",self.export_async)
        self.action(results,"Journal et mesures",self.journal)
        self.science_menu=menu.addMenu("Analyses")
        self.action(self.science_menu,"Paramètres DSP…",self.settings)
        from . import research_ui
        self.action(self.science_menu,"Recherche résiduelle et témoins…",lambda:research_ui.run(self))
        self.action(self.science_menu,"Intégrer ou reprendre la session…",lambda:research_ui.reduction(self))
        self.action(self.science_menu,"Revoir une fiche liée…",lambda:research_ui.reopen(self))
        self.action(self.science_menu,"Injection et récupération sur copie…",lambda:research_ui.inject_campaign(self))
        self.action(self.science_menu,"Simulation DSN · deux heures",lambda:research_ui.reference_window(self))
        from . import astro_ui
        astro_ui.install(self)
        from .atelier import guide
        self.measures=menu.actions()[-1].menu()
        self.help_menu=menu.addMenu("Aide")
        self.action(self.help_menu,"Guide de test et Voyager 1…",lambda:guide(self))
        console.navigation(self,views,reader,results)
        console.mount(self)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,"top_right"):
            self.brand.setVisible(self.width()>=1040)
            self.logs.setVisible(self.width()>=930)
            self.annotation.setVisible(self.width()>=910)
            self.top_right.adjustSize()

    def redock(self,stack=False):
        for d in self.docks:
            d.setFloating(False)
            d.show()
        self.splitDockWidget(*self.docks,C.Qt.Vertical if stack else C.Qt.Horizontal)
        self.resizeDocks(self.docks,[500,500],C.Qt.Vertical if stack else C.Qt.Horizontal)

    def light_display(self):
        for scope in self.scope.values():
            scope.restore({"fill":False,"history":90})
        self.notice.setText("Débit soutenu · historique de 90 lignes, tracés sans remplissage")

    def save_profiles(self):
        publish(self.local/"station.json",dict(version=2,profile=self.station_profile))
        publish(self.local/"methods.json",dict(version=2,methods=self.modes.profile()))
        publish(self.local/"source.json",dict(version=1,settings=self.source_settings))
        publish(self.local/"processing.json",dict(version=1,config=asdict(self.cfg),
                simulation_fs=self.simulator.fs if self.simulator else None))
        publish(self.local/"display.json",dict(version=1,screens=self.recovery.topology(),views={k:v.settings() for k,v in self.scope.items()},
                geometry=bytes(self.saveGeometry().toHex()).decode(),state=bytes(self.saveState().toHex()).decode()))

    def load_profiles(self):
        for name in ["source","processing","display","station","methods"]:
            path=self.local/(name+".json")
            if not path.exists():
                continue
            try:
                entry=json.loads(path.read_text(encoding="utf-8"))
                if name in ("station","methods") and entry["version"]==2:
                    if name=="methods":
                        self.modes.restore(entry["methods"])
                    else:
                        station_rf(None,entry["profile"])
                        self.station_profile=entry["profile"]
                    continue
                if entry["version"]!=1:
                    raise ValueError("Profil incompatible")
                if name=="source":
                    self.source_settings=entry['settings']
                elif name=="processing":
                    if self.pipe is None:
                        self.cfg=Config.load(entry["config"])
                        self.sim_fs=entry.get("simulation_fs")
                    elif not self.pipe.live and not self.pipe.recording and not self.reader:
                        self.configure(Config.load(entry["config"]))
                else:
                    for k,v in entry["views"].items():
                        self.scope[k].restore(v)
                    clock=next((v["clock_mode"] for v in entry["views"].values() if "clock_mode" in v),None)
                    if clock is None and any(v.get("utc_axis") for v in entry["views"].values()):
                        clock="utc"
                    if clock:
                        for scope in self.scope.values():
                            scope.set_clock(clock)
                    self.restoreGeometry(C.QByteArray.fromHex(entry["geometry"].encode()))
                    self.restoreState(C.QByteArray.fromHex(entry["state"].encode()))
                    self.recovery.restore(entry.get("screens"))
            except Exception as exc:
                self.notice.setText(f"Profil {name} ignoré · {exc}")

    def halt(self):
        if self.pipe.recording:
            self.pipe.end_record()
        self.loop.setChecked(False)
        self.pipe.stop.set()
        self.notice.setText("Arrêt demandé · finalisation des données acceptées")

    def toggle_source(self):
        if not self.pipe.done.is_set():
            self.halt()
        elif self.reader:
            self.replay(*self.saved_range)
        elif self.mode in ("SDRBridge","SoapySDR"):
            self.start_live(self.source_settings)
        elif self.simulator:
            self.simulate(self.cfg,self.simulator.fs,self.rf,self.station,self.simulator.carrier)
        elif self.mode=="Fichier":
            self.open_file()
        else:
            self.demo()

    def switch_source(self,name):
        self.panels["A"].source.setCurrentText(self.mode.split()[0])
        if self.pipe.recording:
            raise ValueError("Clore la capture avant tout changement de source")
        if name=="Simulation":
            self.demo()
        elif name=="SoapySDR":
            self.radio_inspect()
        elif name=="SDRBridge":
            self.live("SDRBridge")
        else:
            self.open_file()

    def start(self,mode,source,cfg,reader=None,live=False,preload=0.,realtime=True,*,link=None,station=None):
        if self.pipe:
            if self.pipe.recording:
                raise ValueError("Clore la capture avant de changer de source")
            self.pipe.stop.set()
            if self.pipe.live and not self.pipe.done.is_set() or self.pipe.writer_state=="Finalisation":
                self.open_generation+=1
                generation=self.open_generation
                old=self.pipe
                pending_rf=self.rf
                self.rf=old.rf
                self.notice.setText("Finalisation de la source avant ouverture…")
                def resume():
                    if generation!=self.open_generation or self.closing:
                        return
                    if not old.done.is_set() and (old.live or old.writer_state=="Finalisation"):
                        C.QTimer.singleShot(60,resume)
                        return
                    self.rf=pending_rf
                    self.guard(lambda:self.start(mode,source,cfg,reader,live,preload,realtime,link=link,station=station))
                C.QTimer.singleShot(60,resume)
                return
        self.restart=None
        self.open_generation+=1
        self.debounce.stop()
        self.gesture=self.waiting=None
        self.radio=link
        self.ranges=[]
        self.show_fi=False
        self.station=station if station is not None else legacy(asdict(self.rf))
        self.mode,self.reader,self.cfg=mode,reader,cfg
        if mode!="Fichier":
            self.file_stream=None
        self.inspector.set_source(self.source_settings,mode=="SoapySDR" and live)
        self.chain.load(self.station)
        self.panels["A"].source.setCurrentText(mode.split()[0])
        self.panels["A"].keep.setChecked(True)
        self.badge.setText("●  "+mode)
        self.pick=None
        self.pipe=Pipeline(cfg,rf=self.rf)
        self.pipe.station=self.station
        if self.clock_panel:
            self.diagnostic.clear()
            self.analyse_iq.setEnabled(True)
        self.pause.setChecked(False)
        self.susp.setChecked(False)
        self.playback.setVisible(reader is not None)
        self.change_speed()
        self.rec.setText("●  Enregistrer")
        self.adjust.setChecked(False)
        for view in self.scope.values():
            view.freeze(False)
            view.rbw.cancel()
            if view.rbw.editor:
                view.rbw.editor.close()
            view.reset()
            view.set_live(live)
        self.scope["A"].restore({"rf_axis":bool(self.rf.chain)})
        self.band_dirty=True
        self.fft_key=None
        blocks=source(self.pipe)
        self.simulator=blocks if isinstance(blocks,Simulator) else None
        self.sim_pending=None
        self.pipe.start(blocks,realtime,preload,live)
        self.notice.setText(self.inspect.toolTip())
        self.identify()
        self.status()

    def simulate(self,cfg,fs,rf=None,station=None,carrier=None):
        if self.pipe and self.pipe.recording:
            raise ValueError("Clore la capture avant de passer en simulation")
        self.loop.setChecked(False)
        self.rf=rf or RF(100e6,((8300e6,1),))
        carrier=carrier or (Config().law if fs==NARROW else Law(cfg.law.q,cfg.law.slope))
        generator=Simulator(self.rf,fs,carrier)
        self.start("Simulation",lambda _:generator,cfg,preload=24. if fs==NARROW else .3,station=station)

    def demo(self):
        startup=self.pipe is None
        saved=self.cfg
        cfg,fs=initial(saved,self.sim_fs) if startup else (Config(),NARROW)
        self.simulate(cfg,fs)
        if fs==WIDE:
            self.notice.setText("Simulation 2 Méch/s · accord mémorisé compatible · A et B réglables localement")
        elif startup and saved!=cfg:
            self.warn("Ancien réglage incompatible avec la simulation · loi de démonstration chargée")

    def wide_demo(self):
        self.simulate(WIDE_CONFIG,WIDE)
        self.notice.setText("Simulation 2 Méch/s · porteuse à +122 055,02 Hz · A et B réglables localement")

    def live(self,name=None):
        if self.pipe.recording:
            raise ValueError("Clore la capture avant de changer de récepteur")
        if self.radio and not self.pipe.done.is_set():
            self.radio_inspect()
            self.warn("SoapySDR actif · arrêtez la source avant une autre connexion")
            return
        from .sources_ui import SourceDialog
        dlg=SourceDialog(self,dict(self.source_settings,name=name) if name else self.source_settings)
        if dlg.exec_():
            self.start_live(dlg.values())

    def start_live(self,d):
        from .radio import RadioLink
        from .live import open_live
        if self.pipe.recording:
            self.warn("Clore la capture avant tout redémarrage")
            return
        if self.pipe.live and not self.pipe.done.is_set():
            self.restart=d
            self.halt()
            return
        self.source_settings=d
        self.rf=station_rf(None,self.station_profile)
        link=RadioLink() if d["name"]=="SoapySDR" else None
        self.start(d["name"],lambda p:open_live(d,p.stop,p.report,radio=link),
                   Config(Law(),max(1,round(d["fs"]/2000))),live=True,realtime=False,
                   link=link,station=self.station_profile)

    def tracking(self):
        from .sources_ui import tracking_dialog
        tracking_dialog(self)

    def clock_info(self):
        if not self.pipe.last:
            raise ValueError("Aucun bloc IQ disponible")
        source=self.context().get("source",{})
        W.QMessageBox.information(self,"Références de station",
            observing.clock_summary(self.pipe.last,source.get("reference_events",[])))

    def background(self,job,ready,check=True,*,finished=None):
        from .research_ui import Task
        generation=self.open_generation
        task=Task(self,job)
        self.jobs.append(task)
        def finish():
            self.jobs.remove(task)
            if finished and not self.closing and generation==self.open_generation:
                finished()
            task.deleteLater()
        def receive(value):
            if not self.closing and (not check or self.open_generation==generation):
                self.guard(lambda:ready(value))
        task.result.connect(receive)
        task.problem.connect(self.warn)
        task.finished.connect(finish)
        task.start()

    def open_session(self,path,recover=False):
        self.open_generation+=1
        self.notice.setText("Vérification de la session…")
        self.background(lambda:Reader(path,recover=recover),lambda r:self.replay(r,recover=recover))

    def open_file(self):
        if self.pipe.recording:
            raise ValueError("Clore la capture avant l’ouverture")
        name=W.QFileDialog.getOpenFileName(self,"Session ou fichier IQ",str(self.sessions),
            "Données IQ (session.json *.sigmf-meta *.sigmf-data *.wav *.raw *.iq *.bin)")[0]
        if not name:
            return
        path=Path(name)
        if path.name=="session.json":
            return self.open_session(path)
        suffix=path.suffix.lower()
        if suffix.startswith(".sigmf"):
            stream=lambda:formats.iter_sigmf(path)
        elif suffix==".wav":
            stream=lambda:formats.iter_wav(path)
        else:
            load=dialogs.raw(self,path,defer=True)
            if load is None:
                return
            stream=lambda:iter((load(),))
        def prepare():
            blocks=stream()
            return next(blocks),blocks
        def launch(pair):
            from itertools import chain
            if self.pipe.recording:
                raise ValueError("Capture en cours")
            f,blocks=pair
            self.rf=RF(f.center)
            self.file_stream=stream
            self.start("Fichier",lambda _:chain((f,),blocks),Config(Law(),max(1,round(f.fs/2000))),realtime=False)
            self.notice.setText(path.name+" · IQ en lecture seule")
        self.open_generation+=1
        self.notice.setText("Ouverture et vérification des IQ…")
        self.background(prepare,launch)

    def recover(self):
        path=W.QFileDialog.getExistingDirectory(self,"Dossier de session",str(self.sessions))
        if path:
            self.open_session(path,recover=True)

    def catalog(self):
        from .storage import Catalog
        name=W.QFileDialog.getOpenFileName(self,"Journal de session",str(self.sessions),"session.json")[0]
        if name:
            data=Catalog(name)
            self.show_text("Journal en lecture seule",json.dumps(
                dict(context=data.context,events=data.events,results=data.results()),
                ensure_ascii=False,indent=2))

    def saved_spectrum(self):
        from .products import spectrum
        import pyqtgraph as pg
        if not self.reader:
            raise ValueError("Ouvrez une session avec des spectres archivés")
        rows=[e for e in self.reader.events if e["type"]=="spectrum"]
        if not rows:
            raise ValueError("Aucun spectre enregistré")
        i,ok=W.QInputDialog.getInt(self,"Spectres archivés","Numéro de FFT",1,1,len(rows))
        if ok:
            row=rows[i-1]
            hz,psd=spectrum(self.reader.path,row)
            w=pg.PlotWidget()
            w.setWindowTitle(f"{row['product']}   ·   t {row['t0']:.3f} s   ·   puissance {row['power_fs']:.4g} FS")
            w.setLabel("left","PSD linéaire",units="FS/Hz")
            w.setLabel("bottom","Fréquence relative",units="Hz")
            w.plot(hz,psd,pen="#39d5e4")
            self.windows.append(w)
            w.show()

    def open_product(self):
        name=W.QFileDialog.getOpenFileName(self,"Produits IQ",str(self.sessions),"session.json")[0]
        if name:
            def choose(r):
                choices=sorted({p["product"] for p in r.parts} & {"A","B","F"})
                if not choices:
                    raise ValueError("Session sans IQ")
                choice,ok=W.QInputDialog.getItem(self,"Voie IQ","A brute, F filtrée fixe, B corrigée",choices,0,False)
                if ok:
                    self.replay(r,product=choice)
            self.background(lambda:Reader(name),choose)

    def replay(self,path,start=None,stop=None,cfg=None,recover=False,product=None,*,reference=None):
        if self.pipe.recording:
            raise ValueError("Clore la capture avant de rejouer")
        r=path if isinstance(path,Reader) else Reader(path,recover=recover)
        products={p["product"] for p in r.parts}
        if product is None:
            product=next((k for k in ("A","B","F") if k in products),None)
        first=next(r.frames(product,start,stop),None)
        if first is None:
            raise ValueError("Aucune donnée dans cette sélection")
        data=first.meta.get("segment_rf") or r.context.get("rf") or {}
        profile=first.meta.get("station_profile") or r.context.get("station") or {}
        if "stages" not in profile:
            profile=legacy(data)
        self.rf=station_rf(first.center,profile)
        if reference:
            self.rf,profile=reference
        if product in ("F","B"):
            cfg=replace(cfg or Config(),law=Law(),factor=1)
        elif cfg is None:
            if "processing" in r.context:
                cfg=Config.load(r.context["processing"])
            else:
                q=(r.analyses() or [{}])[0].get('nco',{}).get('q_hz',0.)
                cfg=Config(Law(q),max(1,round(first.fs/2000)))
        def blocks(pipe):
            if reference:
                pipe.conversion_revision=1
            size=max(1,min(65536,round(first.fs/5)))
            for f in _playback_frames(r,product,start,stop,size):
                if product=="A" and f.meta.get("segment_rf") and not reference:
                    f=replace(f,meta=dict(f.meta,replay_chain=f.meta["segment_rf"],
                                          replay_station=f.meta.get("station_profile",profile)))
                yield f
        self.saved_range=r,start,stop,cfg,recover,product
        self.start("Relecture "+product,blocks,cfg,r,station=profile)
        self.session_label.setText(r.path.name+"   /   IQ "+product)
        self.notice.setText(f"{r.path.name}  ·  {r.manifest['provenance']}  ·  {len(r.events)} événements  ·  {len(r.results())} mesures")

    def change_speed(self,*args):
        if self.pipe:
            self.pipe.speed=int(self.speed.currentText()[1:]) if self.reader else 1.

    def pause_read(self,on):
        (self.pipe.pause.set if on else self.pipe.pause.clear)()

    def suspend(self,on):
        (self.pipe.suspend.set if on else self.pipe.suspend.clear)()

    def jump(self):
        if not self.reader:
            raise ValueError("Ouvrez une session")
        t,ok=W.QInputDialog.getDouble(self,"Relecture","Temps relatif (s)",0.,0.,1e10,4)
        if ok:
            f=self.pipe.last
            self.replay(self.reader,(f.origin+round(t*f.fs))*f.meta.get("stride",1),cfg=self.cfg,product=self.saved_range[-1])

    def last_record(self):
        if self.pipe.recording:
            self.pipe.end_record()
        path=self.pipe.path
        if not path:
            path=max((p.parent for p in self.sessions.glob("*/session.json")
                      if not p.parent.name.startswith("Voyager-")),
                     key=lambda p:p.stat().st_mtime,default=None)
        if not path:
            raise ValueError("Aucune capture enregistrée")
        if self.pipe.writer_state=="Finalisation":
            C.QTimer.singleShot(150,lambda:self.guard(self.last_record))
            return
        self.open_session(path)

    def capture(self):
        p=self.pipe
        if p.recording:
            p.end_record()
            self.rec.setText("●  Enregistrer")
            return
        if p.last is None or p.done.is_set():
            raise ValueError("Démarrez un flux avant la capture")
        selected=observing.choose(self,self.cfg,p.last,shutil.disk_usage(self.sessions).free)
        if selected:
            self.begin_record(*selected)

    def begin_record(self,products="AB",format_a="cf32_le"):
        p=self.pipe
        path=self.sessions/(datetime.now().strftime("%Y%m%d-%H%M%S-")+uuid4().hex[:6])
        context=self.context()
        context.update(products=list(products),formats={"A":format_a,"B":"cf32_le","F":"cf32_le"},
                       stage_f="fixed_extraction")
        p.record(path,products,context)
        self.rec.setText("■  Clore la capture")
        self.notice.setText(f"Capture {products} · {path}")
        return path

    def context(self):
        d=self.reader.context.get("source",{}) if self.reader else self.source_settings if self.pipe.live else {}
        return {"rf":asdict(self.rf),"provenance":self.reader.manifest['provenance'] if self.reader else self.mode.lower(),
                "target":self.reader.context.get("target") if self.reader else d.get('target',{"name":self.mode}),
                "source":d,"station":self.station,"methods":self.modes.profile(),"stage_b":"corrected","processing":asdict(self.cfg)}

    def reprocess(self,cfg):
        """Recalcul complet après la dernière trame, avec la nouvelle grille ou référence RF."""
        p=self.pipe
        old=list(p.previous.copy())
        if p.product:
            old.append(p.product)
        if self.reader:
            ref=(self.rf,self.station) if p.conversion_revision else None
            self.replay(self.reader,*self.saved_range[1:3],cfg=cfg,product=self.saved_range[-1],reference=ref)
        else:
            stream=self.file_stream
            def blocks(pipe):
                yield from stream()
            self.start("Fichier",blocks,cfg,realtime=False,station=self.station)
        self.pipe.previous.extend(old[-6:])

    def configure(self,cfg):
        p=self.pipe
        if self.cfg==cfg:
            self.sync_fft()
            return
        a_changed=self.cfg.a!=cfg.a
        b_changed=replace(self.cfg,a=cfg.a)!=cfg
        fft_only=replace(self.cfg,a=cfg.a,b=cfg.b)==cfg
        if b_changed and (self.reader or self.file_stream) and p.done.is_set():
            self.reprocess(cfg)
            return
        p.configure(cfg)
        self.cfg=cfg
        if self.reader:
            self.saved_range=(*self.saved_range[:3],cfg,*self.saved_range[4:])
        if a_changed:
            self.scope["A"].reset()
            if p.done.is_set():
                self.regrid_a()
        if b_changed:
            self.scope["B"].reset(keep_zoom=fft_only)
            self.band_dirty=True
        self.sync_fft()
        if b_changed and fft_only and p.last:
            fs=p.last.fs/cfg.factor
            self.notice.setText(f"RBW B {metric(fs/cfg.b.n)} · FFT {fmt(cfg.b.n/fs,6)} s · nouveau cumul B")
        else:
            self.notice.setText("Nouvelle analyse · nouveau cumul B" if b_changed else "Résolution A modifiée · cumul B conservé")

    def regrid_a(self):
        from .dsp import Windows
        from collections import deque
        p,cfg,r=self.pipe,self.cfg,self.reader
        bounds=self.saved_range if r else None
        stream=self.file_stream
        def compute():
            grid=Windows(cfg.a)
            rows=deque(maxlen=max(1,min(768,(32<<20)//(cfg.a.n*cfg.a.pad*16))))
            if r:
                blocks=_playback_frames(r,bounds[-1],*bounds[1:3],block=65536)
            elif stream:
                blocks=stream()
            else:
                with p.lock:
                    blocks=list(p.history)
            last=None
            for f in blocks:
                if last and (last.identity!=f.identity or last.end!=f.first):
                    grid=Windows(cfg.a,gap=True)
                rows.extend(("A",row,cfg) for row in grid.feed(f))
                last=f
            return rows
        self.background(compute,lambda rows:self.draw(rows) if self.pipe is p else None)

    def settings(self):
        def update(cfg):
            if replace(self.cfg,a=cfg.a,b=cfg.b)==cfg:
                self.configure(cfg)
            else:
                self.digital(cfg)
        dialogs.processing(self,self.cfg,self.pipe.last,self.rf,on_change=update)

    def band(self,low,high):
        f=self.pipe.last
        if not (self.adjust.isChecked() and f and high>low):
            return
        q=self.epoch_q()
        if q is None:
            raise ValueError("Prédiction indisponible")
        factor=round(f.fs/(high-low))
        if not 1<=factor<=10000:
            raise ValueError("Décimation hors limites")
        law=displaced(self.cfg.law,(low+high)/2-q)
        self.digital(replace(self.cfg,law=law,factor=factor))
        self.band_dirty=True

    def show_mean(self):
        p=self.pipe
        product=p.product
        b=self.scope["B"]
        if product and product.row.acquisition.revision==p.revision:
            gaps=p.timeline.stats["gap"]+p.counts["unknown_loss"]
            b.cumulative(product.row.hz,product.power,product.info(gaps))
        else:
            b.cumulative(None,None,{})

    def tick(self):
        p=self.pipe
        self.guard(self.read_radio)
        if self.restart and p.done.is_set():
            d,self.restart=self.restart,None
            self.guard(lambda:self.start_live(d))
            return
        f=p.last
        if f:
            if self.sim_pending is not None and f.center==self.sim_pending:
                self.sim_pending=None
                self.notice.setText("Centre simulé appliqué · FI "+fmt(f.center,6)+" Hz")
            if p.cfg!=self.cfg:
                self.cfg=p.cfg
                self.band_dirty=True
            if self.reader and not p.conversion_revision and f.meta.get("replay_chain"):
                self.station=f.meta["replay_station"]
                self.rf=station_rf(f.center,self.station)
            elif self.rf.center!=f.center:
                self.rf=replace(self.rf,center=f.center)
            key=(f.fs,self.cfg.factor,self.cfg.a,self.cfg.b)
            if self.fft_key!=key:
                self.sync_fft()
                self.fft_key=key
            for k,scope in self.scope.items():
                scope.fft_progress(p.remaining[k] if scope.history.last is None and not p.done.is_set() else None)
        entries=p.drain()
        if entries:
            self.batch.emit(entries)
        if p.done.is_set() and self.reader and self.loop.isChecked() and not p.error:
            self.guard(lambda:self.replay(*self.saved_range))
            return
        self.draws+=1
        self.guard(self.identify)
        if self.draws%4==1:
            self.guard(self.status)

    def draw(self,entries):
        p=self.pipe
        for k,r,cfg in entries:
            if k=="A" and cfg.a!=self.cfg.a:
                continue
            if k=="B" and (replace(cfg,a=self.cfg.a)!=self.cfg or
                            r.acquisition and r.acquisition.revision!=p.revision):
                continue
            law=r.acquisition.law if r.acquisition else cfg.law
            if k=="A":
                t=(r.t0+r.t1)/2
                q=float(law.evaluate(t)[0]) if law and law.valid(t) else None
                self.scope[k].predict(q,0.)
            self.scope[k].fft_progress(None)
            self.scope[k].push(r,r.acquisition.rf if r.acquisition else self.rf,law)
        q=self.epoch_q()
        if q is not None and (not self.adjust.isChecked() or self.band_dirty):
            half=p.last.fs/(2*self.cfg.factor)
            self.scope["A"].set_band(q-half,q+half)
            self.band_dirty=False
        self.show_mean()

    def status(self):
        p=self.pipe
        f=p.last
        if f:
            if self.rf.center!=f.center:
                self.rf=replace(self.rf,center=f.center)
            center=f"{f.center/1e6:.6f} MHz" if f.center is not None else "centre inconnu"
            from .aim import prediction
            # Le dernier bloc analysé peut encore appartenir à l’accord précédent.
            law=p.current_law if self.cfg.law.source==CONTINUOUS else self.cfg.law
            prediction_text=prediction(f,self.rf,self.cfg,law=law)
            self.info.setText(f"{p.state}    /    {center}    ·    {f.fs:g} éch/s    ·    t {f.t0:.2f} s    ·    utile {p.useful:.2f} s    /    {prediction_text}    /    {p.writer_state}")
        stats=p.timeline.stats
        reason="Cible B hors bande" if p.reason=="Hors bande" else p.reason
        alarm=p.error or reason or ("⚠ File ≥75 %" if any(q.qsize()>=q.maxsize*.75 for q in (p.disk,p.work)) else "")
        if p.quality.get("dc_protected"):
            alarm+=" · cible protégée à 0 Hz"
        if p.quality.get("iq_alert"):
            alarm+=" · vérifier I/Q"
        if p.live and f:
            from .live import pointing_summary
            self.info.setToolTip(pointing_summary(f))
        else:
            self.info.setToolTip("")
        now=time.monotonic()
        old=getattr(p,"disk_meter",(p.started,0))
        p.disk_meter=(now,p.counts['bytes'])
        rate=(p.counts["bytes"]-old[1])/max(now-old[0],.001)
        self.health.setToolTip(f"DC {p.quality.get('dc_abs',0):.4g} · rapport I/Q {p.quality.get('ratio_iq')} · saturations {p.counts['disk_full']} / {p.counts['dsp_full']}")
        self.health.setText(f"{alarm}   CPU {self.process.cpu_percent():.0f} %    ·    RAM {self.process.memory_info().rss/2**20:.0f} Mio    ·    Files DSP {p.work.qsize()} / disque {p.disk.qsize()}    ·    Retard {p.lag*1000:.0f} ms    ·    Pertes {stats['missing']} + {p.counts['A_lost']} / DSP {p.counts['DSP_lost']}    ·    Doublons {stats['duplicate_samples']}    ·    Écrêtages {p.quality.get('clipped',0)}    ·    {rate/1e6:.2f} Mo/s · {p.counts['bytes']/1e6:.2f} Mo écrits    ·    {shutil.disk_usage(self.home).free/1e9:.1f} Go libres")

        self.stop_btn.setText("Démarrer" if p.done.is_set() else "Arrêter")
        self.rec.setEnabled(bool(p.recording or (f and not p.done.is_set())))
        self.rec.setText("■  Clore la capture" if p.recording else "●  Enregistrer")
        self.badge.setText(("○  " if p.done.is_set() else "●  ")+self.mode)
        available=p.contiguous()
        duration=(available[1]-available[0])/f.fs if f and available else 0
        self.margin="—"
        if f:
            from .aim import tuning
            try:
                result=tuning(f,self.rf,self.cfg,law=law)
                self.margin=metric(result["margin_hz"])
                if result["margin_hz"]<0:
                    alarm=alarm or ("Cible B hors bande" if result["exit_s"]==0 else "Sortie de bande prévue pour B")
            except ValueError:
                pass
        if p.counts["unknown_loss"]:
            alarm=alarm or f"Ruptures IQ · {p.counts['unknown_loss']} de durée inconnue"
        lost=stats["missing"]+p.counts["A_lost"]+p.counts["DSP_lost"]
        if lost:
            alarm=alarm or f"Pertes · {lost} éch."
        elapsed=fmt(f.t0,1)+" s" if f else "—"
        kind="IQ "+self.saved_range[-1]+" · session" if self.reader else "Tampon A  "+fmt(duration,2)+" s"
        text=[f"t   {elapsed}   /   B utile  {fmt(p.useful,2)} s",kind,
              "⚠  "+alarm if alarm else "Marge  "+self.margin+"   ·   "+p.state,
              "●  "+p.writer_state+"  "+fmt(p.counts["bytes"]/1e6,1)+" Mo" if p.recording else
              ("Capture inactive" if p.writer_state=="Inactif" else "Capture  ·  "+p.writer_state)]
        for i,(w,s) in enumerate(zip(self.indicators,text)):
            w.setText(w.fontMetrics().elidedText(s,C.Qt.ElideRight,max(36,w.width())))
            w.setToolTip(s+"\n"+self.info.text()+"\n"+self.health.text())
            color="#ffbd75" if alarm and i==2 else "#78e5be" if i==2 or i==3 and p.recording else "#b8cfe1"
            if w.property("color")!=color:
                w.setProperty("color",color)
                w.setStyleSheet("color:"+color)
        self.update_export()
        if self.clock_panel and self.clock_panel.isVisible():
            continuity=(f"Lacunes IQ datées  {stats['gap']}  ·  IQ manquants  {stats['missing']}\n"
                        f"Ruptures de durée inconnue  {p.counts['unknown_loss']}  ·  FFT non affichées  {p.counts['coalesced']}\n"
                        f"IQ non traités  {p.counts['DSP_lost']}  ·  IQ A non écrits  {p.counts['A_lost']}")
            self.counters.setPlainText("\n\n".join(filter(None,(continuity,self.info.text(),self.info.toolTip(),
                                            self.health.text(),self.health.toolTip()))))
            self.analyse_iq.setVisible(bool(f and self.mode not in ("Relecture B","Relecture F")))
            self.shift_iq.setVisible(self.mode=="SoapySDR")
            self.shift_iq.setEnabled(self.panels["A"].avoid.isEnabled())
            self.event_log.setPlainText("\n".join(str(s) for s in list(p.log.copy())[-8:]))

    def health_panel(self):
        if self.clock_panel is None:
            self.clock_panel=W.QWidget(objectName="healthPanel")
            layout=W.QVBoxLayout(self.clock_panel)
            layout.setContentsMargins(6,6,6,6)
            self.counters=W.QPlainTextEdit(objectName="rxCounters",readOnly=True)
            layout.addWidget(self.counters,4)
            self.analyse_iq=W.QPushButton("Analyser le tampon IQ A",objectName="inspectRawIQ")
            self.analyse_iq.clicked.connect(lambda:self.guard(self.inspect_iq))
            self.shift_iq=W.QPushButton("Décaler A de 10 kHz et garder B en RF…",objectName="shiftReceiver")
            self.shift_iq.clicked.connect(lambda:self.guard(self.offset_center))
            row=W.QHBoxLayout()
            row.addWidget(self.analyse_iq)
            row.addWidget(self.shift_iq)
            layout.addLayout(row)
            self.diagnostic=W.QPlainTextEdit(objectName="iqDiagnostic",readOnly=True)
            self.diagnostic.setPlaceholderText("Contrôle ponctuel de A avant correction et décimation. "
                "Mesure du niveau par milliseconde et du creux au centre du récepteur. Aucun réglage modifié.")
            self.diagnostic.setMinimumHeight(155)
            layout.addWidget(self.diagnostic,4)
            layout.addWidget(W.QLabel("Derniers événements"))
            self.event_log=W.QPlainTextEdit(objectName="rxEvents",readOnly=True)
            layout.addWidget(self.event_log,1)
        self.inspect_widget("Santé du flux et diagnostics",self.clock_panel,"A")
        self.guard(self.status)

    def inspect_iq(self):
        from .mode_analysis import freeze
        from .flow import inspect_iq
        p=self.pipe
        span=p.contiguous()
        if not span or not p.last or self.mode in ("Relecture F","Relecture B"):
            raise ValueError("Aucun tampon A disponible")
        start,end,segment=span
        start=max(start,end-4_000_000,end-round(2*p.last.fs))
        request=freeze(p,None,(start,end,segment))
        frame=request.frame
        label=(f"A · {self.mode} · centre {fmt(frame.center,4)} Hz · "
               f"t {fmt(frame.t0,4)} à {fmt((end-frame.origin)/frame.fs,4)} s")
        self.diagnostic.setPlainText(label+"\nAnalyse en cours…")
        self.analyse_iq.setEnabled(False)
        def run():
            try:
                return inspect_iq(request.read())
            except ValueError as exc:
                return str(exc)
        def show(text):
            self.diagnostic.setPlainText(label+"\n"+text)
        self.background(run,show,finished=lambda:self.analyse_iq.setEnabled(True))

    def closeEvent(self,event):
        self.restart=None
        self.debounce.stop()
        self.chain.debounce.stop()
        for view in self.scope.values():
            view.rbw.cancel()
        self.timer.stop()
        self.pipe.stop.set()
        if not self.closing:
            self.closing=True
            try:
                if not self.atelier:
                    self.save_profiles()
            except Exception as exc:
                self.notice.setText(str(exc))
        if any(job.isRunning() for job in self.jobs) or not self.pipe.done.is_set():
            self.notice.setText("Finalisation des opérations en cours…")
            self.setEnabled(False)
            C.QTimer.singleShot(40,self.close)
            event.ignore()
            return
        self.modes.timer.stop()
        for w in self.windows:
            w.close()
        event.accept()

    def tune_signal(self,key,x,line):
        """Centrer B sur le signal à son époque, sans toucher à la FI ni à la grille."""
        if self.panels["B"].lock.isChecked():
            raise ValueError("Cadran B verrouillé")
        if self.mode in ("Relecture F","Relecture B") or self.pipe.last is None:
            raise ValueError("IQ A absents")
        if self.gesture or self.waiting or self.sim_pending is not None:
            raise ValueError("Accord en cours · attendez les nouveaux IQ avant de régler B")
        if line.rf!=self.rf or self.pipe.last.center!=self.rf.center:
            raise ValueError("L’accord de A a changé · choisissez une ligne du nouvel accord")
        law=self.cfg.law
        if law.source==CONTINUOUS:
            # Le suivi en direct ne conserve pas forcément la table de cette ligne.
            if not line.law or (line.law.source,line.law.target)!=(law.source,law.target):
                raise ValueError("Suivi différent de celui de la ligne")
            law=replace(line.law,bias=law.bias)
        if not law.valid(line.mid) or self.epoch_q() is None:
            raise ValueError("Prédiction indisponible à cette date")
        # A donne un décalage IQ. B donne un résidu autour du centre alors affiché.
        center=float(law.evaluate(line.mid)[0])
        delta=x-center if key=="A" else x+(line.q-center)
        self.digital(replace(self.cfg,law=displaced(self.cfg.law,delta)))
        self.identify()

    def select(self,k,f0,f1,t0,t1):
        if not self.pipe.last or t1<=t0:
            return
        left=self.scope[k].line_at(t0+1e-8)
        right=self.scope[k].line_at(t1-1e-8)
        shown=self.scope[k].shown
        indices=[i for i,line in enumerate(shown) if line is left or line is right]
        if (not left or not right or left.segment!=right.segment or left.rf!=right.rf or not indices
                or None in shown[min(indices):max(indices)+1]):
            self.notice.setText("Sélection hors segment")
            return
        mid=(t0+t1)/2
        law=left.law
        q=float(law.evaluate(mid)[0]) if law and law.valid(mid) else (
            (left.q+right.q)/2 if k=="B" else left.expected)
        a=(f0+f1)/2+(q if k=="B" else 0.)
        sky=(left.rf or self.rf).sky(a)
        start=left.start-left.radius
        stride=round(self.pipe.last.fs/self.scope[k].displayed_fft[0]) if k=="B" else 1
        stop=right.stop+right.radius-stride+1
        slope=(f1-f0)/(t1-t0)
        if k=="B" and law and law.valid(t0) and law.valid(t1):
            slope+=float(law.evaluate(t1)[0]-law.evaluate(t0)[0])/(t1-t0)
        residual=a-q if q is not None else None
        self.pick=dict(start=start,stop=stop,segment=left.segment,view=k,a_hz=a,sky_hz=sky,
                       b_hz=residual,t0=t0,t1=t1,slope=slope,rf=asdict(left.rf or self.rf))
        if k=="B":
            self.scope["A"].mark(a,mid)
        elif residual is not None:
            self.scope["B"].mark(residual,mid)
        rf="RF inconnue" if sky is None else f"RF {fmt(sky,3)} Hz"
        self.notice.setText(f"{fmt(mid,4)} s   ·   A {fmt(a,3,True)} Hz   ·   B {fmt(residual,3,True)} Hz   ·   {rf}")
        detail=self.scope[k].measure(f0,f1) if self.scope[k].last else ""
        self.notice.setToolTip(f"IQ A [{start}, {stop}[ · {left.segment}\n"+detail)

    def selected_iq(self):
        """Fixer la sélection avant toute lecture différée ou boîte de dialogue."""
        from .mode_analysis import freeze
        if not self.pick:
            raise ValueError("Sélectionnez un intervalle dans le waterfall")
        if self.mode in ("Relecture F","Relecture B"):
            raise ValueError("IQ A non enregistrés")
        start,stop,segment=(self.pick[k] for k in ("start","stop","segment"))
        span=start,stop,segment
        pipe=self.pipe
        try:
            return freeze(pipe,self.reader,span).read
        except ValueError:
            if self.reader or not pipe.path or pipe.writer_state!="Clos":
                raise
            path=pipe.path
            return lambda:freeze(pipe,Reader(path),span).read()

    def selection(self):
        return self.selected_iq()()

    def fit_law(self):
        if not self.pick:
            raise ValueError("Dessinez une trajectoire")
        slope=self.pick["slope"]
        self.digital(replace(self.cfg,law=Law(self.pick["a_hz"]-slope*(self.pick["t0"]+self.pick["t1"])/2,slope)))

    def replay_pick(self):
        if not self.pick:
            if self.reader:
                return self.replay(*self.saved_range)
            raise ValueError("Choisissez une zone dans le waterfall")
        load=self.selected_iq()
        reader,cfg,context=self.reader,self.cfg,self.context()
        path=self.sessions/("extrait-"+uuid4().hex[:12])
        def prepare():
            f=load()
            if reader:
                return reader,f.first,f.end
            with Writer(path,context) as w:
                w.write(f)
            return Reader(path),f.first,f.end
        self.background(prepare,lambda span:self.replay(*span,cfg=cfg))

    def wav(self):
        load=self.selected_iq()
        kind,ok=W.QInputDialog.getItem(self,"Format WAV IQ","Stéréo float32",["HDSDR","SDR++"],0,False)
        if ok:
            name=W.QFileDialog.getSaveFileName(self,"Exporter WAV IQ",str(self.sessions/"extrait.wav"))[0]
            if name:
                self.background(lambda:formats.write_wav(name,load(),kind,"cf32_le")[0],
                                lambda path:self.notice.setText(str(path)),check=False)

    def sigmf(self):
        load=self.selected_iq()
        name=W.QFileDialog.getSaveFileName(self,"Exporter SigMF",str(self.sessions/"extrait.sigmf-meta"))[0]
        if name:
            self.background(lambda:formats.write_sigmf(name,load()),lambda path:self.notice.setText(str(path)),check=False)

    def note(self):
        text,ok=W.QInputDialog.getText(self,"Journal · annotation","Observation ou marqueur ON / OFF")
        if ok and text:
            sample=self.pick["start"] if self.pick else self.pipe.last.first
            self.pipe.annotate(sample,"annotation",text=text,selection=self.pick,rf=asdict(self.rf))
            with (self.local/"annotations.jsonl").open("a",encoding="utf-8") as file:
                file.write(json.dumps(dict(sample=str(sample),note=text,source=self.mode,
                         selection=self.pick,rf=asdict(self.rf),
                         session=self.reader.session if self.reader else self.pipe.last.session,
                         host=datetime.now().astimezone().isoformat()),ensure_ascii=False)+"\n")
            self.notice.setText(text)

    def show_text(self,title,text):
        window=W.QPlainTextEdit()
        window.setReadOnly(True)
        window.resize(850,580)
        window.setWindowTitle(title)
        window.setStyleSheet(STYLE)
        window.setPlainText(text)
        self.windows.append(window)
        window.show()

    def journal(self):
        rows=[f"{t}   {msg}" for t,msg in list(self.pipe.log.copy())]
        if self.reader:
            rows+=[json.dumps(r,ensure_ascii=False,indent=2) for r in self.reader.events+self.reader.results()]
        path=self.local/"annotations.jsonl"
        if path.exists():
            rows.append(path.read_text(encoding="utf-8"))
        self.show_text("Journal · événements et résultats","\n".join(rows) or "Aucun événement pour le moment")

    def screenshot(self):
        name=self.sessions/(uuid4().hex[:10]+".png")
        self.grab().save(str(name))
        self.notice.setText(str(name))

    def update_export(self):
        title={"cumulative":"le cumul","last":"la FFT","visual":"le PNG","science":"le résultat"}
        self.export_button.setText("Exporter "+title.get(self.product_kind(),""))

    def product_kind(self):
        return "science" if self.modes.result_visible() else self.scope["B"].displayed_product

    def displayed_record(self,kind):
        if self.mode in ("Relecture F","Relecture B"):
            raise ValueError("IQ A absents · seule la capture PNG de cette vue est disponible")
        view=self.scope["B"]
        if kind=="last":
            return Product.last(view.last)
        current=view.displayed_cumulative
        if kind=="cumulative" and current and "record" in current[2]:
            return current[2]["record"]
        raise ValueError("Aucun cumul B disponible dans cette vue")

    def export(self,kind=None,*,defer=False,record=None):
        kind=kind or self.product_kind()
        historical=record is not None
        if record is None:
            if kind=="science":
                return self.modes.export_result()
            if kind=="visual":
                return self.screenshot()
            record=self.displayed_record(kind)
        inputs=(record,self.reader,self.pipe,self.sessions,self.context())
        image=None if historical else self.grab()
        def complete(value):
            path,analysis=value
            if image is not None and not image.save(str(path/(analysis+".png"))):
                raise OSError("Résultat enregistré, écriture PNG impossible")
            name="Cumul B" if record.kind=="cumulative" else "Dernière FFT B"
            files="CSV, JSON et NPZ" if historical else "CSV, JSON, NPZ et PNG"
            self.notice.setText(f"{name} · {record.count} FFT · {files} · {path.name} / {analysis[:8]}")
            return path
        if defer:
            return self.background(lambda:save_product(*inputs),complete,check=False)
        return complete(save_product(*inputs))

    def export_async(self,kind=None):
        return self.export(kind,defer=True)

    def export_choices(self):
        menu=self.export_menu
        menu.clear()
        for kind,name in [("last","Dernière FFT B"),("cumulative","Cumul scientifique B")]:
            action=self.action(menu,name,lambda k=kind:self.export_async(k))
            try:
                self.displayed_record(kind)
            except ValueError as exc:
                action.setEnabled(False)
                action.setToolTip(str(exc))
        if self.modes.has_result():
            self.action(menu,"Résultat de la méthode",self.modes.export_result)
        self.action(menu,"Capture de la fenêtre · PNG",self.screenshot)
        menu.addSeparator()
        self.action(menu,"Sélection IQ A · WAV…",self.wav)
        self.action(menu,"Sélection IQ A · SigMF…",self.sigmf)
        self.action(menu,"Cumuls précédents…",self.history_products)

    def history_products(self):
        records=list(reversed(self.pipe.previous.copy()))
        if not records:
            raise ValueError("Aucun cumul précédent dans cette observation")
        panel=W.QWidget()
        box=W.QVBoxLayout(panel)
        pipe,reader=self.pipe,self.reader
        def use(record,replay):
            if pipe is not self.pipe:
                raise ValueError("Observation terminée · ouvrez l’historique de la session voulue")
            if not replay:
                return self.export(record=record,defer=True)
            if pipe.live or pipe.recording or self.mode in ("Relecture F","Relecture B"):
                raise ValueError("Terminez la réception ou ouvrez la session A avant de rejouer")
            acq=record.row.acquisition
            first,end=record.span
            segment=record.row.segment
            context=dict(self.context(),processing=asdict(acq.cfg),rf=asdict(acq.rf),station=acq.station)
            path=self.sessions/("extrait-"+uuid4().hex[:12])
            def prepare():
                data=reader
                if data is None and pipe.path and pipe.writer_state=="Clos":
                    data=Reader(pipe.path)
                if data and data.availability(first,end,segment=segment)[0]:
                    return data
                frame=pipe.extract_frame(first,end,segment)
                with Writer(path,context) as wr:
                    wr.write(frame)
                return Reader(path)
            def ready(data):
                self.replay(data,first,end,cfg=acq.cfg,reference=(acq.rf,acq.station))
                dock.close()
            self.background(prepare,ready)
        for record in records:
            params=record.parameters()
            label=f"{record.row.segment} · {record.count} FFT · {fmt(record.useful,4)} s · RBW {metric(params['rbw_hz'])}"
            row=W.QHBoxLayout()
            row.addWidget(W.QLabel(label),1)
            for name,replay in (("Rejouer",True),("Exporter",False)):
                button=W.QPushButton(name)
                button.clicked.connect(lambda _,r=record,run=replay:self.guard(lambda:use(r,run)))
                row.addWidget(button)
            box.addLayout(row)
        box.addStretch()
        dock=self.inspect_widget("Cumuls B · actions liées aux IQ disponibles",panel)
        dock.setAttribute(C.Qt.WA_DeleteOnClose)
        dock.destroyed.connect(lambda:self.inspectors.pop(panel,None))
