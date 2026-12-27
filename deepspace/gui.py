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
from . import dialogs,formats,observing
from .dsp import Config,Engine,FFT,Law
from .model import RF,Frame
from .pipeline import Pipeline
from .storage import Reader,Writer,estimate,publish
from .timeline import simulation
from .views import Scope,app_icon

ROOT=Path(__file__).resolve().parents[1]
from .theme import DIALOG_STYLE

STYLE="""
QMainWindow, QDialog, QMenuBar, QStatusBar, QToolBar {background:#071522;}
QWidget {color:#dceaf4; font-family:'Segoe UI'; font-size:13px;}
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
""" + DIALOG_STYLE


class Observatory(W.QMainWindow):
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
        self.setWindowTitle("DeepSpaceDSP   ·   Observation radio")
        self.setWindowIcon(app_icon())
        self.setStyleSheet(STYLE)
        self.resize(1390,840)
        self.resize(self.size().boundedTo(W.QApplication.primaryScreen().availableSize()))
        self.source_settings={}
        self.reader=self.pick=self.pipe=self.saved_range=None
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
            self.scope[key]=widget
            dock.setWidget(widget)
            self.addDockWidget(area,dock)
            self.docks.append(dock)
        self.scope["A"].bandChanged.connect(self.band)
        self.scope["B"].restore({"seconds":0.})
        self.build()
        from .displays import DockRecovery
        self.recovery=DockRecovery(self,self.docks,self.redock)
        self.batch.connect(self.draw)
        self.timer=C.QTimer(self,interval=100)
        self.timer.timeout.connect(self.tick)
        if not atelier:
            self.load_profiles()
        self.demo()
        self.timer.start()

    def guard(self,fun):
        try:
            return fun()
        except Exception as exc:
            self.notice.setText("⚠  "+str(exc))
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
        menu=self.menuBar()
        self.source_menu=menu.addMenu("Sources")
        self.action(self.source_menu,"Simulation reproductible",self.demo)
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
        self.action(reader,"Appliquer la pente dessinée",self.fit_law)
        self.action(reader,"Exporter la sélection en WAV IQ…",self.wav)
        self.action(reader,"Exporter la sélection en SigMF…",self.sigmf)
        results=menu.addMenu("Résultats")
        self.action(results,"Annoter…",self.note)
        self.action(results,"Exporter le spectre et sa provenance",self.export)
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
        self.action(menu.addMenu("Aide"),"Guide de test et Voyager 1…",lambda:guide(self))
        top=self.bar()
        top.addWidget(W.QLabel("DeepSpaceDSP",objectName="title"))
        self.badge=W.QLabel(objectName="badge")
        top.addWidget(self.badge)
        self.action(top,"Simulation",self.demo)
        self.action(top,"Ouvrir",self.open_file)
        self.action(top,"Arrêt",self.halt)
        top.addSeparator()
        self.rec=self.action(top,"●  Enregistrer",self.capture)
        self.action(top,"Revoir",self.last_record)
        top.addSeparator()
        self.action(top,"Loi et FFT",self.settings)
        self.cum=self.action(top,"Cumul B",lambda _:self.show_mean(),True)
        self.susp=self.action(top,"Suspendre DSP",self.suspend,True)
        self.action(top,"Recherche",lambda:research_ui.run(self))
        self.action(top,"Journal",self.journal)
        self.addToolBarBreak()
        self.info=W.QLabel(objectName="info")
        self.bar().addWidget(self.info)
        bottom=self.bar(C.Qt.BottomToolBarArea)
        self.pause=self.action(bottom,"Pause lecture",self.pause_read,True)
        self.speed=dialogs.box(["×1","×2","×4","×10","×50"],"×10")
        self.speed.currentIndexChanged.connect(self.change_speed)
        bottom.addWidget(self.speed)
        self.action(bottom,"Rejouer",self.replay_pick)
        self.action(bottom,"Annoter",self.note)
        self.action(bottom,"Exporter",self.export)
        self.notice=W.QLabel("Glissez la bande dans A ou sélectionnez un signal dans le waterfall B.",objectName="notice")
        self.notice.setSizePolicy(W.QSizePolicy.Expanding,W.QSizePolicy.Preferred)
        bottom.addWidget(self.notice)
        self.health=W.QLabel(objectName="info")
        self.statusBar().addWidget(self.health,1)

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
        publish(self.local/"source.json",dict(version=1,settings=self.source_settings))
        publish(self.local/"processing.json",dict(version=1,config=asdict(self.cfg)))
        publish(self.local/"display.json",dict(version=1,screens=self.recovery.topology(),views={k:v.settings() for k,v in self.scope.items()},
                geometry=bytes(self.saveGeometry().toHex()).decode(),state=bytes(self.saveState().toHex()).decode()))

    def load_profiles(self):
        for name in ["source","processing","display"]:
            path=self.local/(name+".json")
            if not path.exists():
                continue
            try:
                entry=json.loads(path.read_text(encoding="utf-8"))
                if entry["version"]!=1:
                    raise ValueError("Profil incompatible")
                if name=="source":
                    self.source_settings=entry['settings']
                elif name=="processing":
                    self.cfg=Config.load(entry["config"])
                    if self.pipe:
                        self.configure(self.cfg)
                else:
                    for k,v in entry["views"].items():
                        self.scope[k].restore(v)
                    self.restoreGeometry(C.QByteArray.fromHex(entry["geometry"].encode()))
                    self.restoreState(C.QByteArray.fromHex(entry["state"].encode()))
                    self.recovery.restore(entry.get("screens"))
            except Exception as exc:
                self.notice.setText(f"Profil {name} ignoré · {exc}")

    def halt(self):
        self.loop.setChecked(False)
        self.pipe.stop.set()
        self.notice.setText("Arrêt demandé · finalisation des données acceptées")

    def start(self,mode,source,cfg,reader=None,live=False,preload=0.,realtime=True):
        if self.pipe:
            self.pipe.close()
        self.mode,self.reader,self.cfg=mode,reader,cfg
        self.badge.setText(mode.upper())
        self.pick=None
        self.pipe=Pipeline(cfg,rf=self.rf)
        self.pause.setChecked(False)
        self.susp.setChecked(False)
        self.pause.setEnabled(reader is not None)
        self.speed.setEnabled(reader is not None)
        self.change_speed()
        self.rec.setText("●  Enregistrer")
        for view in self.scope.values():
            view.reset()
            view.freeze(False)
        self.band_dirty=True
        self.pipe.start(source(self.pipe),realtime,preload,live)
        self.notice.setText("Glissez la bande dans A ou sélectionnez un signal dans le waterfall B.")

    def demo(self):
        self.loop.setChecked(False)
        self.rf=RF(100e6,((8300e6,1),))
        self.start("Simulation",lambda _:simulation(),self.cfg if self.pipe is None else Config(),preload=24.)

    def live(self):
        from .sources_ui import SourceDialog,open_live
        dlg=SourceDialog(self,self.source_settings)
        if dlg.exec_():
            d=dlg.values()
            self.source_settings=d
            self.rf=RF(None)
            self.start(d["name"],lambda p:open_live(d,p.stop,p.report),
                       Config(Law(),max(1,round(d["fs"]/2000))),live=True,realtime=False)

    def tracking(self):
        from .sources_ui import tracking_dialog
        tracking_dialog(self)

    def clock_info(self):
        if not self.pipe.last:
            raise ValueError("Aucun bloc IQ disponible")
        source=self.context().get("source",{})
        W.QMessageBox.information(self,"Références de station",
            observing.clock_summary(self.pipe.last,source.get("reference_events",[])))

    def conversions(self):
        text,ok=W.QInputDialog.getText(self,"Conversions de la session","Liste JSON [OL Hz, signe], σ, correction déjà soustraite (Hz)",
             text=json.dumps([self.rf.chain,self.rf.sigma,self.rf.upstream]))
        if ok:
            chain,sigma,up=json.loads(text)
            self.rf=RF(self.pipe.last.center,tuple(chain),sigma,float(up))
            self.pipe.rf=self.rf
            self.configure(self.cfg)

    def open_file(self):
        name=W.QFileDialog.getOpenFileName(self,"Session ou fichier IQ",str(self.sessions),
            "Données IQ (session.json *.sigmf-meta *.sigmf-data *.wav *.raw *.iq *.bin)")[0]
        if not name:
            return
        path=Path(name)
        if path.name=="session.json":
            return self.replay(path)
        if path.suffix.startswith(".sigmf"):
            from itertools import chain
            # Une seule lecture de contrôle, y compris pour les grandes voies ATA.
            blocks=formats.iter_sigmf(path)
            f=next(blocks)
            source=lambda _:chain((f,),blocks)
        else:
            f=next(formats.iter_wav(path)) if path.suffix.lower()==".wav" else dialogs.raw(self,path)
            if f is None:
                return
            source=(lambda _:formats.iter_wav(path)) if path.suffix.lower()==".wav" else (lambda _:[f])
        self.rf=RF(f.center)
        self.start("Fichier",source,Config(Law(),max(1,round(f.fs/2000))),realtime=False)

    def recover(self):
        path=W.QFileDialog.getExistingDirectory(self,"Dossier de session",str(self.sessions))
        if path:
            self.replay(path,recover=True)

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
            choices=sorted({p["product"] for p in Reader(name).parts} & {"A","B","F"})
            choice,ok=W.QInputDialog.getItem(self,"Voie IQ","A brute, F filtrée fixe, B corrigée",choices,0,False)
            if ok:
                self.replay(name,product=choice)

    def replay(self,path,start=None,stop=None,cfg=None,recover=False,product=None):
        r=Reader(path,recover=recover)
        products={p["product"] for p in r.parts}
        if product is None:
            product=next((k for k in ("A","B","F") if k in products),None)
        first=next(r.frames(product,start,stop),None)
        if first is None:
            raise ValueError("Aucune donnée dans cette sélection")
        rf=r.context.get("rf") or {}
        chain=rf.get('chain',[(x['lo_hz'],x['sign']) for x in rf.get('lo_chain',[])])
        self.rf=RF(first.center,tuple(chain),rf.get('sigma',rf.get('spectrum_sign',1)),
                   rf.get('upstream',rf.get('upstream_translation_hz',0)))
        if cfg is None:
            if "processing" in r.context:
                cfg=Config.load(r.context["processing"])
            else:
                q=(r.analyses() or [{}])[0].get('nco',{}).get('q_hz',0.)
                cfg=Config(Law(q),max(1,round(first.fs/2000)))
        if product in ("F","B"):
            cfg=Config(Law(),1)
        def blocks(pipe):
            for f in r.frames(product,start,stop,block=max(1,min(65536,round(first.fs/5)))):
                if product in ("F","B"):
                    stride=f.meta['stride']
                    f=replace(f,first=f.first//stride,origin=f.origin//stride)
                yield f
        self.saved_range=path,start,stop,cfg,recover,product
        self.start("Relecture "+product,blocks,cfg,r)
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
            self.replay(self.reader.path,(f.origin+round(t*f.fs))*f.meta.get("stride",1),cfg=self.cfg,product=self.saved_range[-1])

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
        self.replay(path)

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
                "source":d,"stage_b":"corrected","processing":asdict(self.cfg)}

    def configure(self,cfg):
        self.cfg=self.pipe.cfg=cfg
        self.scope["B"].reset()
        self.band_dirty=True
        f=self.pipe.last
        if f:
            self.pipe.annotate(f.end,"processing",config=asdict(cfg),rf=asdict(self.rf))
        if self.reader and self.pipe.done.is_set():
            self.replay(self.reader.path,*self.saved_range[1:3],cfg=cfg,product=self.saved_range[-1])
        self.notice.setText("Nouvelle analyse · cumul réinitialisé")

    def settings(self):
        cfg=dialogs.processing(self,self.cfg,self.pipe.last,self.rf)
        if cfg:
            self.configure(cfg)

    def band(self,low,high):
        f=self.pipe.last
        if f and high>low:
            slope=self.cfg.law.slope
            self.configure(replace(self.cfg,law=Law((low+high)/2-slope*f.t0,slope),
                                   factor=max(1,min(10000,round(f.fs/(high-low))))))

    def show_mean(self):
        b=self.scope["B"]
        if self.cum.isChecked() and self.pipe.latest and self.pipe.cumulative is not None:
            b.cumulative(self.pipe.latest.hz,self.pipe.cumulative)
        else:
            b.cumulative(None,None)

    def tick(self):
        p=self.pipe
        entries=p.drain()
        if entries:
            self.batch.emit(entries)
        if p.done.is_set() and self.reader and self.loop.isChecked() and not p.error:
            self.guard(lambda:self.replay(*self.saved_range))
            return
        self.draws+=1
        if self.draws%4==1:
            self.guard(self.status)

    def draw(self,entries):
        for k,r,cfg in entries:
            if cfg!=self.cfg:
                continue
            if k=="A":
                t=(r.t0+r.t1)/2
                law=self.pipe.current_law
                q=float(law.evaluate(t)[0]) if law and law.valid(t) else None
                self.scope[k].predict(q,0.)
                if q is not None and self.band_dirty:
                    half=self.pipe.last.fs/(2*cfg.factor)
                    self.scope[k].set_band(q-half,q+half)
                    self.band_dirty=False
            self.scope[k].push(r,self.rf,self.pipe.current_law or cfg.law)
        self.show_mean()

    def status(self):
        p=self.pipe
        f=p.last
        if f:
            if self.rf.center!=f.center:
                self.rf=replace(self.rf,center=f.center)
            center=f"{f.center/1e6:.6f} MHz" if f.center is not None else "centre inconnu"
            from .aim import prediction
            prediction_text=prediction(f,self.rf,self.cfg,law=p.current_law)
            self.info.setText(f"{p.state}    /    {center}    ·    {f.fs:g} éch/s    ·    t {f.t0:.2f} s    ·    utile {p.useful:.2f} s    /    {prediction_text}    /    {p.writer_state}")
        stats=p.timeline.stats
        alarm=p.error or p.reason or ("⚠ File ≥75 %" if any(q.qsize()>=q.maxsize*.75 for q in (p.disk,p.work)) else "")
        if p.quality.get("dc_protected"):
            alarm+=" · cible protégée à 0 Hz"
        if p.quality.get("iq_alert"):
            alarm+=" · vérifier I/Q"
        if p.live and f:
            from .sources_ui import pointing_summary
            self.info.setToolTip(pointing_summary(f))
        now=time.monotonic()
        old=getattr(p,"disk_meter",(p.started,0))
        p.disk_meter=(now,p.counts['bytes'])
        rate=(p.counts["bytes"]-old[1])/max(now-old[0],.001)
        self.health.setToolTip(f"DC {p.quality.get('dc_abs',0):.4g} · rapport I/Q {p.quality.get('ratio_iq')} · saturations {p.counts['disk_full']} / {p.counts['dsp_full']}")
        self.health.setText(f"{alarm}   CPU {self.process.cpu_percent():.0f} %    ·    RAM {self.process.memory_info().rss/2**20:.0f} Mio    ·    Files DSP {p.work.qsize()} / disque {p.disk.qsize()}    ·    Retard {p.lag*1000:.0f} ms    ·    Pertes {stats['missing']} + {p.counts['A_lost']} / DSP {p.counts['DSP_lost']}    ·    Doublons {stats['duplicate_samples']}    ·    Écrêtages {p.quality.get('clipped',0)}    ·    {rate/1e6:.2f} Mo/s · {p.counts['bytes']/1e6:.2f} Mo écrits    ·    {shutil.disk_usage(self.home).free/1e9:.1f} Go libres")

    def closeEvent(self,event):
        if any(job.isRunning() for job in self.jobs):
            self.notice.setText("Publication du calcul en cours · fermeture à la fin")
            C.QTimer.singleShot(500,self.close)
            event.ignore()
            return
        self.timer.stop()
        try:
            self.pipe.close()
            if not self.atelier:
                self.save_profiles()
        except Exception as exc:
            self.notice.setText(str(exc))
            if not self.pipe.done.is_set():
                self.timer.start()
                event.ignore()
                return
        for w in self.windows:
            w.close()
        event.accept()

    def select(self,k,f0,f1,t0,t1):
        left=self.scope[k].line_at(t0+1e-8)
        right=self.scope[k].line_at(t1-1e-8)
        if not left or not right or left.segment!=right.segment:
            self.notice.setText("Sélection hors segment")
            return
        f=self.pipe.last
        mid=(t0+t1)/2
        law=getattr(left,'law',None) or self.pipe.current_law
        q=0.
        if k=="B":
            if law and law.valid(mid):
                q=float(law.evaluate(mid)[0])
            else:
                q=(left.q+right.q)/2
        a=(f0+f1)/2+q
        sky=(getattr(left,'rf',None) or self.rf).sky(a)
        start=left.start-left.radius
        stop=right.stop+right.radius-(self.cfg.factor-1 if k=="B" else 0)
        self.pick=dict(start=start,stop=stop,segment=left.segment,view=k,a_hz=a,sky_hz=sky,
                       t0=t0,t1=t1,slope=(f1-f0)/(t1-t0)+(self.cfg.law.slope if k=="B" else 0.))
        if k=="B":
            self.scope["A"].mark(a,mid)
        else:
            self.band(a-f.fs/self.cfg.factor/2,a+f.fs/self.cfg.factor/2)
        rf="RF inconnue" if sky is None else f"RF {sky:.2f} Hz"
        self.notice.setText(f"{mid:.3f} s   ·   A {a:+.2f} Hz   ·   {rf}   ·   IQ [{start}, {stop}[")
        self.notice.setToolTip(self.scope[k].measure(f0,f1) if self.scope[k].last else "")

    def selection(self):
        if not self.pick:
            raise ValueError("Sélectionnez un intervalle dans le waterfall")
        a,b=self.pick['start'],self.pick['stop']
        segment=self.pick['segment']
        if self.reader:
            if self.mode in ("Relecture F","Relecture B"):
                raise ValueError("IQ A non enregistrés")
            ok,reason=self.reader.availability(a,b,segment=segment)
            if not ok:
                raise ValueError(reason)
            data=self.reader.extract(a,b,segment=segment)
            f=next(self.reader.frames(start=a,stop=b,segment=segment))
        else:
            try:
                data=self.pipe.extract(a,b,segment)
                f=self.pipe.last
            except ValueError:
                if not self.pipe.path or self.pipe.writer_state!="Clos":
                    raise
                reader=Reader(self.pipe.path)
                data=reader.extract(a,b,segment=segment)
                f=next(reader.frames(start=a,stop=b,segment=segment))
        return replace(f,first=a,iq=data,segment=segment)

    def fit_law(self):
        if not self.pick:
            raise ValueError("Dessinez une trajectoire")
        slope=self.pick["slope"]
        self.configure(replace(self.cfg,law=Law(self.pick["a_hz"]-slope*(self.pick["t0"]+self.pick["t1"])/2,slope)))

    def replay_pick(self):
        if not self.pick:
            if self.reader:
                return self.replay(*self.saved_range)
            raise ValueError("Choisissez une zone dans le waterfall")
        f=self.selection()
        if self.reader:
            path=self.reader.path
        else:
            path=self.sessions/("extrait-"+uuid4().hex[:12])
            with Writer(path,self.context()) as w:
                w.write(f)
        self.replay(path,f.first,f.end,self.cfg)

    def wav(self):
        f=self.selection()
        kind,ok=W.QInputDialog.getItem(self,"Format WAV IQ","Stéréo float32",["HDSDR","SDR++"],0,False)
        if ok:
            name=W.QFileDialog.getSaveFileName(self,"Exporter WAV IQ",str(self.sessions/"extrait.wav"))[0]
            if name:
                self.notice.setText(str(formats.write_wav(name,f,kind,"cf32_le")[0]))

    def sigmf(self):
        f=self.selection()
        name=W.QFileDialog.getSaveFileName(self,"Exporter SigMF",str(self.sessions/"extrait.sigmf-meta"))[0]
        if name:
            self.notice.setText(str(formats.write_sigmf(name,f)))

    def note(self):
        text,ok=W.QInputDialog.getText(self,"Journal · annotation","Observation ou marqueur ON / OFF")
        if ok and text:
            sample=self.pick["start"] if self.pick else self.pipe.last.first
            self.pipe.annotate(sample,"annotation",text=text)
            with (self.local/"annotations.jsonl").open("a",encoding="utf-8") as file:
                file.write(json.dumps(dict(sample=str(sample),note=text,source=self.mode,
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

    def export(self):
        row=self.scope["B"].last
        if row is None:
            raise ValueError("Aucune FFT B disponible")
        if self.mode in ("Relecture F","Relecture B"):
            raise ValueError("Export lié aux IQ A indisponible sur B seule")
        start,stop=row.start-row.radius,row.stop+row.radius-self.cfg.factor+1
        span=dict(source_start=str(start),source_end_exclusive=str(stop))
        if self.reader and not self.reader.incomplete and self.sessions in self.reader.path.parents:
            r=self.reader
        else:
            path=self.sessions/("mesure-"+uuid4().hex[:12])
            if self.reader:
                x=self.reader.extract(start,stop,segment=row.segment)
                f=next(self.reader.frames(start=start,stop=stop,segment=row.segment))
            else:
                x=self.pipe.extract(start,stop,row.segment)
                f=self.pipe.last
            with Writer(path,self.context()) as w:
                w.write(replace(f,first=start,iq=x,segment=row.segment))
            r=Reader(path)
        peak=int(np.argmax(row.psd))
        b=float(row.hz[peak])
        result=dict(qualification="FFT B intervalle, maximum descriptif",uncertainty=None,
                center_hz_effective=self.rf.center,sky_hz=self.rf.sky(b,row.q),f_A_hz=b+row.q,f_B_hz=b,
                enbw_hz=row.enbw,bin_spacing_hz=float(row.hz[1]-row.hz[0]),start_s=row.t0,end_s=row.t1,
                used_s=row.t1-row.t0,power_FS=float(row.psd.sum()*(row.hz[1]-row.hz[0])),
                target=r.context.get("target"),time_domain="relative",segment_id=row.segment)
        analysis=r.save_analysis(dict(**self.context(),used=[span],mask=[],weights=[1],excluded=[]),
                    result,dict(hz=row.hz,psd_FS_Hz=row.psd))
        self.grab().save(str(r.path/(analysis+".png")))
        self.notice.setText(f"FFT B, CSV, JSON, NPZ et PNG · {r.path.name} / {analysis[:8]}")
        return r.path
