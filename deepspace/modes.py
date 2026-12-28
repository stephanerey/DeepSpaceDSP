"""Guided measurement dock. The receiver and the selected science method are independent."""
from dataclasses import replace
from datetime import datetime,timezone
import csv
import json
import math
from pathlib import Path

from PyQt5 import QtCore as C, QtWidgets as W

from . import mode_analysis as calc
from .mode_analysis import (MODES,EXPLORE,DSN,FLUX,HI,ECHO,PULSAR,RECENT,PICK,ARCHIVE,
                            JOURNAL,ASSOCIATE,FIL,DEMO)
from .mode_views import ResultView,hint,num
from .model import Law
from .rbw import resolution
from .research_ui import Task
from .tracking import CONTINUOUS

ACTIONS = dict(zip(MODES,("Mesurer","Rechercher","Mesurer","Comparer","Analyser","Replier")))
KINDS = ("Sans correction","Fixe","Pente","Table UTC","Antrack figé","Antrack continu")
LIVE_FIELDS = ("law","q","slope","rate","coherent")
TARGETS = {EXPLORE:"Libre",DSN:"Saisie libre",FLUX:"Source étendue",HI:"H I · 21 cm",
           ECHO:"Lune",PULSAR:"Pulsar à préciser"}


def combo(name,items):
    widget = W.QComboBox(objectName=name)
    widget.addItems(items)
    widget.setMinimumContentsLength(6)
    widget.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
    widget.setSizePolicy(W.QSizePolicy.Expanding,W.QSizePolicy.Fixed)
    return widget


def button(name,title,handler):
    w = W.QPushButton(title,objectName=name)
    w.clicked.connect(lambda:handler())
    return w


def panel():
    scroll = W.QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(W.QFrame.NoFrame)
    page = W.QWidget(objectName="scienceForm")
    scroll.setStyleSheet("""
        QScrollArea, QWidget#scienceForm {background:#0d2032; border:none;}
        QWidget#scienceForm QLineEdit, QWidget#scienceForm QComboBox {
            background:#102b40; color:#e7f2fc; border:1px solid #335571; border-radius:4px; padding:4px 7px;
        }
        QWidget#scienceForm QLineEdit:focus, QWidget#scienceForm QComboBox:focus {
            border-color:#70e1bc;
        }
        QWidget#scienceForm QCheckBox {spacing:6px; padding:3px 1px;}
        QWidget#scienceForm QLabel {color:#b4cfdf;}
        QWidget#scienceForm QLabel#scienceOrigin {color:#74dfc9;}
    """)
    form = W.QFormLayout(page)
    form.setFieldGrowthPolicy(W.QFormLayout.AllNonFixedFieldsGrow)
    form.setRowWrapPolicy(W.QFormLayout.WrapLongRows)
    form.setHorizontalSpacing(10)
    form.setVerticalSpacing(6)
    form.setContentsMargins(9,8,9,8)
    scroll.setWidget(page)
    return scroll,form


def inline(*widgets):
    row = W.QWidget()
    line = W.QHBoxLayout(row)
    line.setContentsMargins(0,0,0,0)
    line.setSpacing(5)
    for w in widgets:
        line.addWidget(w)
    return row


def scalar(text):
    number = float(text.replace(" ","").replace(",","."))
    if not math.isfinite(number):
        raise ValueError("Nombre non fini")
    return number


class Modes(C.QObject):
    def __init__(self,window,scopeB):
        super().__init__(window)
        self.window = window
        self.mode = combo("scienceMode",MODES)
        self.mode.setStyleSheet("QComboBox {color:#74e7c4; background:#123b36; border:1px solid #206557;}")
        self.target = combo("scienceTarget",[])
        self.target.setEditable(True)
        self.target.setInsertPolicy(W.QComboBox.NoInsert)
        self.target.setToolTip("Cible indépendante du SDR et de la loi. Saisir un nom ou choisir une entrée.")
        self.mode.setToolTip("Méthode de mesure · laisse la réception et les réglages DSP inchangés")
        self.body = W.QTabWidget(objectName="scienceBody")
        self.body.setDocumentMode(True)
        self.body.tabBar().setDrawBase(False)
        self.body.setStyleSheet("""
            QTabWidget#scienceBody::pane {border:none; background:#0d2032;}
            QTabWidget#scienceBody QTabBar::tab {color:#c3d6e5; border-bottom:2px solid #102236;}
            QTabWidget#scienceBody QTabBar::tab:selected {
                color:#71e8c1; border-bottom:2px solid #71e8c1; background:#16394a;
            }
        """)
        self.body.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Ignored)
        self.body.addTab(scopeB,"Canal B")
        self.scopeB = scopeB
        self.law = button("scienceLaw","Loi",lambda:self.show_page("Doppler") if self.uses_b() else self.channel())
        self.band = button("scienceBand","Bande",lambda:self.show_page("Avancé" if self.uses_b() else self.search_page))
        self.details = button("scienceDetails","Détails DSP",self.parameters)
        self.action = button("scienceAction","Mesurer…",self.primary)
        self.action.setStyleSheet("QPushButton {background:#70e1bc; color:#052320; font-weight:600;"
                                  "border:1px solid #78e5c4; border-radius:4px; padding:2px 6px;}"
                                  "QPushButton:hover {background:#9df2d8;}"
                                  "QPushButton:disabled {background:#253e4a; color:#a1b6bb; border-color:#385365;}")
        self.row = inline(self.law,self.band,self.details,self.action)
        self.row.setObjectName("scienceActions")
        self.row.setFixedHeight(31)
        self.row.setMinimumWidth(0)
        for i,w in enumerate((self.law,self.band,self.details,self.action)):
            w.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Fixed)
            w.setFixedHeight(28)
            self.row.layout().setStretch(i,(24,24,23,29)[i])
        self.fields,self.methods,self.catalog = {},{},{}
        self.suggestions = {}
        self.failure = None
        self.active = None
        self.busy = False
        self.reference = None
        self.result = self.view = None
        self.result_token = None
        self.generation = 0
        self._building = False
        self.mode.currentTextChanged.connect(self._switch)
        self.target.currentTextChanged.connect(self._target)
        self.body.currentChanged.connect(self._tab)
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(450)
        self._switch(self.mode.currentText())

    def uses_b(self):
        return self.active in (EXPLORE,DSN)

    def has_result(self):
        return self.result is not None

    def result_visible(self):
        return self.has_result() and self.body.currentWidget() is self.view

    def _values(self):
        vals = {}
        for key,w in self.fields.items():
            if isinstance(w,W.QCheckBox):
                vals[key] = w.isChecked()
            elif isinstance(w,W.QComboBox):
                vals[key] = w.currentText()
            else:
                vals[key] = w.text()
        return vals

    def _remember(self):
        if self.active:
            fields = self._values()
            # The live channel belongs to the receiver, not to a target profile.
            for k in ("path","witness","date",*LIVE_FIELDS):
                fields.pop(k,None)
            self.methods[self.active] = dict(target=self.target.currentText(),fields=fields)

    def profile(self):
        self._remember()
        return dict(version=1,mode=self.active,methods=self.methods.copy(),
                    catalog=self.catalog.copy(),suggestions=self.suggestions.copy())

    def restore(self,profile):
        if not isinstance(profile,dict):
            return
        self.active = None
        self.methods = dict(profile.get("methods") or {})
        self.catalog = dict(profile.get("catalog") or {})
        self.suggestions = dict(profile.get("suggestions") or {})
        self.mode.blockSignals(True)
        self.mode.setCurrentText(profile.get("mode",EXPLORE))
        self.mode.blockSignals(False)
        self._switch(self.mode.currentText())

    def _field(self,form,key,label,default,*,tip=""):
        if isinstance(default,bool):
            w = W.QCheckBox(label)
            w.setChecked(default)
            label = ""
            w.toggled.connect(self.refresh)
        elif isinstance(default,(list,tuple)):
            w = combo("science_"+key,default)
            w.currentTextChanged.connect(self.refresh)
        else:
            w = W.QLineEdit(str(default))
            w.setMinimumWidth(45)
            w.textChanged.connect(self.refresh)
        w.setObjectName("science_"+key)
        w.setProperty("caption",label)
        if tip:
            w.setToolTip(tip)
        self.fields[key] = w
        if label:
            form.addRow(label,w)
        else:
            form.addRow(w)
        return w

    def _live_field(self,form,key,label,callback):
        edit = self._field(form,key,label,"",tip="Entrée ou sortie du champ pour modifier le canal B.")
        def finish():
            if not self._building and self.fields.get(key) is edit and edit.isModified():
                edit.setModified(False)
                callback()
        edit.editingFinished.connect(finish)

    def _switch(self,mode):
        if self.active==mode:
            return
        self._remember()
        self._building = True
        self.generation += 1
        self.failure = None
        self.active = mode
        self.result = self.view = self.result_token = None
        self.fields = {}
        self._active_grid = self._active_law = None
        self.pages = {}
        self.weights = {}
        self.body.setCurrentIndex(0)
        while self.body.count()>1:
            child = self.body.widget(1)
            self.body.removeTab(1)
            child.deleteLater()
        values = self.methods.get(mode,{})
        self.target.clear()
        labels = [TARGETS[mode],*self.catalog,"Antrack"]
        if mode==DSN:
            labels += ["Voyager 1","Test Doppler"]
        self.target.addItems(list(dict.fromkeys(labels)))
        self.target.setCurrentText(values.get("target",TARGETS[mode]))
        self.search_page = "Recherche" if mode==DSN else "Mesure"
        if self.uses_b():
            self._doppler()
        self._inputs()
        if mode==DSN:
            self._controls()
        self._advanced()
        for key,value in values.get("fields",{}).items():
            w = self.fields.get(key)
            if isinstance(w,W.QCheckBox):
                w.setChecked(bool(value))
            elif isinstance(w,W.QComboBox):
                w.setCurrentText(str(value))
            elif isinstance(w,W.QLineEdit):
                w.setText(str(value))
        self._building = False
        if not self.uses_b():
            self.show_page(self.search_page)
        self._tab()
        self.refresh()

    def _page(self,label):
        widget,form = panel()
        self.pages[label] = widget
        self.body.addTab(widget,label)
        return form

    def _inputs(self):
        mode = self.active
        f = self._page(self.search_page)
        entries = [RECENT,PICK,ARCHIVE]
        if mode==PULSAR:
            entries.append(FIL)
        if mode==ECHO:
            entries.extend([JOURNAL,ASSOCIATE])
        if not self.uses_b():
            entries.append(DEMO)
        self.entry = self._field(f,"entry","Origine",entries)
        self.origin = hint()
        self.origin.setObjectName("scienceOrigin")
        self.origin.setStyleSheet("color:#74dfc9")
        f.addRow(self.origin)
        self.status = hint()
        self.status.setObjectName("scienceStatus")
        f.addRow(self.status)
        self.duration = self._field(f,"duration","Durée retenue (s)",20 if mode==DSN else 2)
        self.use_available = button("useAvailable","Prendre la plage disponible",self._use_available)
        self.open_archive = button("openModeSession","Session A…",lambda:self._call("open_file"))
        self.range_row = inline(self.use_available,self.open_archive)
        f.addRow(self.range_row)
        if mode in (ECHO,PULSAR):
            self.path = W.QLineEdit(objectName="science_path")
            self.path.setPlaceholderText("Fichier local")
            self.path.textChanged.connect(self.refresh)
            self.fields["path"] = self.path
            self.path_row = inline(self.path,button("chooseScienceFile","Parcourir…",self._choose_file))
            f.addRow(self.path_row)
        if mode==EXPLORE:
            self._field(f,"center","Centre dans A (Hz)","",tip="Vide pour utiliser le zéro de B à mi-intervalle")
            self._field(f,"width","Demi-bande (Hz)","",tip="Vide pour reprendre la demi-bande utile de B")
            f.addRow(button("matchMarker","Reprendre le repère A",self._marker))
            f.addRow(inline(button("markNote","Annoter",lambda:self._call("note")),
                           button("markIQ","Extraire les IQ",lambda:self._call("sigmf"))))
        elif mode==DSN:
            self._field(f,"span","Résidu ± Hz",100)
            self._field(f,"step","Pas de dérive (Hz/s)","",tip="Vide pour RBW B / 20 · onze pentes autour de zéro")
            self._field(f,"holdout","Réserver la seconde moitié à la confirmation",True)
            f.addRow(inline(button("searchControl","Témoins",lambda:self.show_page("Témoins")),
                           button("searchModel","Doppler",lambda:self.show_page("Doppler"))))
        elif mode==FLUX:
            self._field(f,"band","Bande centrée (Hz)","",tip="Vide pour toute la bande A")
            self._field(f,"seconds","Intégration (s)","",tip="Vide pour un pas automatique")
            f.addRow(hint("Gain stable requis. Déplacer les trois plateaux ON – OFF – ON sur le résultat pour exclure les mouvements."))
            f.addRow(inline(button("scienceLoads","Charges…",lambda:self._astro("hot_cold_dialog")),
                           button("scienceTransit","Transit CSV…",lambda:self._astro("transit_table"))))
        elif mode==HI:
            self.hi_status = hint()
            self.hi_status.setObjectName("scienceOffState")
            f.addRow(self.hi_status)
            self.save_off = button("scienceOff","Mémoriser les IQ A comme OFF",self.hold_off)
            f.addRow(self.save_off)
            self._field(f,"rest","Repos (Hz)",str(calc.HI_REST))
            self._field(f,"line_offset","Centre − repos (Hz)",0)
            self._field(f,"width","Demi-bande (Hz)",5000)
            self._field(f,"masks","Bins exclus de A","",tip="Indices de grille A séparés par des virgules")
            f.addRow(hint("Vitesse radio topocentrique · témoins des deux côtés de la bande"))
        elif mode==ECHO:
            self._field(f,"date","Date UTC du journal","").setPlaceholderText("AAAA-MM-JJ")
            self._field(f,"cycle","Cycle du journal",1)
            self._field(f,"center","Centre dans A (Hz)",0)
            self._field(f,"width","Signal ± Hz",20)
            self._field(f,"outer","Témoins jusqu’à ± Hz",200)
            f.addRow(hint("Journal seul sans spectre IQ. Aucun retard sans référence d’émission qualifiée."))
            f.addRow(button("echoExpert","Cycles et références avancés…",lambda:self._astro("import_echo")))
        elif mode==PULSAR:
            self._field(f,"period","Période apparente (s)","")
            self._field(f,"dm","DM (pc·cm⁻³)","")
            self._field(f,"channels","Canaux de A",256)
            self._field(f,"average","FFT par instant",1)
            self._field(f,"bins","Cases de phase",256)
            self._field(f,"subints","Sous-intégrations",32)
            self._field(f,"masks","Canaux exclus","",tip="Indices depuis zéro séparés par des virgules")
            self._field(f,"trial","Période témoin (µs)",5)
            f.addRow(hint("Phase relative. Pour une phase au site, ouvrir les éphémérides avec date et station vérifiées."))
            f.addRow(button("sitePrediction","Éphémérides et recherche locale…",self._pulsar))

    def _doppler(self):
        f = self._page("Doppler")
        self.prediction = hint()
        self.prediction.setObjectName("predictionSummary")
        f.addRow(self.prediction)
        self._field(f,"nominal","RF nominale (Hz)","")
        self._field(f,"source","Provenance","")
        self._field(f,"epoch","Époque de référence","")
        self._field(f,"error","Incertitude (Hz)","")
        f.addRow(hint("Retenir la cible mémorise aussi les réglages de mesure proposés pour cette méthode."))
        f.addRow(inline(button("addTarget","Retenir la cible",self._record_target),
                        button("loadTarget","Catalogue JSON…",self._load_target)))
        self.suggest = button("suggestMethod","Reprendre les réglages de cette cible",self._suggest)
        f.addRow(self.suggest)
        self.kind = self._field(f,"law","Loi Doppler",KINDS)
        self.kind.activated.connect(self._apply_law)
        self._live_field(f,"q","Décalage initial (Hz)",self._apply_law)
        self._live_field(f,"slope","Dérive (Hz/s)",self._apply_law)
        f.addRow(button("useNominal","Utiliser la RF nominale en fixe",self._nominal))
        f.addRow(button("modeTracking","Suivi détaillé",lambda:self._call("tracking")))
        f.addRow(hint("La sélection d’une cible ne pilote aucun appareil. Les lois utilisent le temps depuis l’origine des IQ."))

    def _controls(self):
        f = self._page("Témoins")
        f.addRow(hint("Même entrée A · prédiction active, accord fixe et pente témoin. Une session OFF se choisit sur un autre pointage."))
        self._field(f,"witness","Session OFF (option)","")
        f.addRow(button("chooseWitness","Choisir une session OFF…",self._witness))
        self._field(f,"chunk","Tronçon (s)",60).textChanged.connect(lambda _:self.weights.clear())
        self.fields["holdout"].toggled.connect(lambda _:self.weights.clear())
        self.duration.textChanged.connect(lambda _:self.weights.clear())
        f.addRow(button("shortWeights","Poids et exclusions…",self._weight_editor))
        self.long_state = hint()
        f.addRow(self.long_state)
        self.long_run = button("longReduce","Intégrer ou reprendre…",self._long)
        f.addRow(self.long_run)

    def _advanced(self):
        f = self._page("Avancé")
        self.metrics = hint()
        self.metrics.setObjectName("modeFFTInfo")
        f.addRow(self.metrics)
        if self.uses_b():
            self._live_field(f,"rate","Débit B (éch/s)",self._channel)
            self._live_field(f,"coherent","Durée FFT B (s)",self._channel)
            self.preview = hint()
            f.addRow(self.preview)
            f.addRow(button("modeSettings","N, K, fenêtre, recouvrement, I/Q et DC…",lambda:self._call("settings")))
        f.addRow(hint("Un ajout de zéros affine la grille sans améliorer la résolution du signal."))
        f.addRow(button("channelReturn","Retour au canal B",self.channel))

    def _tab(self,*_):
        if self._building:
            return
        self.body.tabBar().setVisible(self.body.currentIndex()!=0 or not self.uses_b() or self.has_result())
        self.body.setFocusPolicy(C.Qt.NoFocus if self.body.tabBar().isHidden() else C.Qt.TabFocus)
        self.refresh()

    def show_page(self,name):
        if name in self.pages:
            self.body.setCurrentWidget(self.pages[name])
            self.body.tabBar().show()

    def parameters(self):
        if self.body.currentIndex()==0:
            self.show_page(self.search_page)
        elif self.body.currentWidget() is self.pages["Avancé"]:
            self.channel()
        else:
            self.show_page("Avancé")

    def channel(self):
        self.body.setCurrentIndex(0)

    def _call(self,name):
        self.window.guard(lambda:getattr(self.window,name)())

    def _astro(self,name):
        from . import astro_ui
        self.window.guard(lambda:getattr(astro_ui,name)(self.window))

    def _pulsar(self):
        from .folding_ui import fold_input
        self.window.guard(lambda:fold_input(self.window,self.entry.currentText()==FIL))


    def _value(self,key,default=None,integer=False):
        text = self.fields[key].text().strip()
        if not text and default is not None:
            return default
        name = self.fields[key].property("caption") or key
        try:
            return int(text) if integer else scalar(text)
        except ValueError as exc:
            raise ValueError(f"Vérifier le champ « {name} »") from exc

    def _target(self,*_):
        if self._building:
            return
        if self.uses_b():
            entry = self._target_record()
            for field,key in (("nominal","hz"),("source","source"),("epoch","epoch"),("error","uncertainty_hz")):
                value = entry.get(key)
                self.fields[field].setText(str(value) if value is not None else "")
        self.refresh()

    def _target_record(self):
        name = self.target.currentText().strip()
        if name=="Antrack":
            f = getattr(getattr(self.window,"pipe",None),"last",None)
            if f and isinstance(f.meta.get("target"),dict):
                return dict(f.meta["target"])
        reader = getattr(self.window,"reader",None)
        if reader and name not in self.catalog:
            entry = reader.context.get("target")
            if isinstance(entry,dict) and entry.get("name")==name:
                return dict(entry)
        return dict(self.catalog.get(name,dict(name=name)))

    def _store_entry(self,entry):
        self.catalog[entry["name"]] = entry
        if self.target.findText(entry["name"])<0:
            self.target.addItem(entry["name"])
        self.target.setCurrentText(entry["name"])
        self._target()

    def _suggest(self):
        profile = self.suggestions.get(self.active,{}).get(self.target.currentText(),{})
        for key,value in profile.items():
            w = self.fields.get(key)
            if isinstance(w,W.QLineEdit):
                w.setText(value)
            elif isinstance(w,W.QCheckBox):
                w.setChecked(value)
        if "rate" in profile or "coherent" in profile:
            self._channel()
        self.show_page(self.search_page)

    def _record_target(self):
        def record():
            name = self.target.currentText().strip()
            source = self.fields["source"].text().strip()
            hz = self._value("nominal")
            if not name or name=="Antrack" or hz<=0 or not source:
                raise ValueError("Nom, provenance et fréquence nominale positive requis")
            error = self._value("error") if self.fields["error"].text().strip() else None
            if error is not None and error<0:
                raise ValueError("Incertitude négative")
            values = self._values()
            keys = ("duration","span","step","holdout","chunk","rate","coherent","center","width")
            self.suggestions.setdefault(self.active,{})[name] = {k:values[k] for k in keys if k in values}
            self._store_entry(dict(name=name,hz=hz,source=source,
                                   epoch=self.fields["epoch"].text().strip() or None, uncertainty_hz=error))
        self.window.guard(record)

    def _load_target(self):
        path = W.QFileDialog.getOpenFileName(self.window,"Entrée de catalogue",filter="Catalogue (*.json)")[0]
        if path:
            def read():
                from .telemetry import CatalogueEntry
                return CatalogueEntry(**json.loads(Path(path).read_text(encoding="utf-8-sig"))).record()
            self._work(read,self._store_entry)

    def _nominal(self):
        def fill():
            entry = self._target_record()
            if entry.get("start_utc_s") is not None or entry.get("end_utc_s") is not None:
                from .telemetry import CatalogueEntry
                f = self.window.pipe.last
                when = f.meta.get("time") or {} if f else {}
                if when.get("time_domain")!="utc_qualified" or not when.get("utc"):
                    raise ValueError("Époque IQ non qualifiée. Validité du catalogue inconnue.")
                date = datetime.fromisoformat(when["utc"])
                if date.tzinfo is None:
                    raise ValueError("Fuseau manquant dans la date IQ")
                instant = date.timestamp()+(f.first-int(when["sample_anchor"]))/f.fs
                CatalogueEntry(**entry).value_at(instant)
            self.fields["q"].setText(str(self.window.rf.a(self._value("nominal"))))
            self.kind.setCurrentText("Fixe")
            self._apply_law()
        self.window.guard(fill)

    def _apply_law(self):
        from .live import pointing_law
        w = self.window
        cfg = w.cfg
        f = getattr(w.pipe,"last",None)
        kind = self.kind.currentText()
        if kind in KINDS[3:]:
            # Keep the effective law visible if loading fails or is cancelled.
            self._active_law = None
            self._sync_live(f)
        def apply(law):
            if cfg.law!=law:
                changed = replace(cfg,law=law)
                if kind in KINDS[:3]:
                    w.digital(changed)
                else:
                    w.configure(changed)
            if kind in KINDS[1:3]:
                # A slope of zero must still leave the slope editor available.
                self._active_law = (id(w.pipe),law)
            self.refresh()
        def choose():
            if kind==KINDS[0]:
                return apply(Law())
            if kind in KINDS[1:3]:
                return apply(Law(self._value("q"),self._value("slope") if kind==KINDS[2] else 0.))
            if not f:
                raise ValueError("Démarrer une source IQ")
            if kind==KINDS[4]:
                return apply(pointing_law(f,w.rf))
            if kind==KINDS[5]:
                entry = f.meta.get("target") or {}
                return apply(Law(source=CONTINUOUS,target=entry.get("name")))
            time = f.meta.get("time") or {}
            if time.get("time_domain")!="utc_qualified" or not time.get("utc"):
                raise ValueError("Table UTC impossible sans date IQ qualifiée")
            stamp = datetime.fromisoformat(time["utc"])
            if stamp.tzinfo is None:
                raise ValueError("Date IQ sans fuseau")
            anchor = stamp.timestamp()-(int(time["sample_anchor"])-f.origin)/f.fs
            path = W.QFileDialog.getOpenFileName(w,"Table UTC ISO 8601 et Hz dans A",filter="CSV (*.csv)")[0]
            if not path:
                return
            def load():
                pairs = []
                with open(path,encoding="utf-8-sig") as file:
                    for date,hz in csv.reader(file):
                        dt = datetime.fromisoformat(date)
                        if dt.tzinfo is None:
                            raise ValueError("Fuseau manquant dans la table UTC")
                        pairs.append((dt.timestamp(),float(hz)))
                return Law.utc(pairs,anchor)
            self._work(load,apply)
        w.guard(choose)

    def _cfg(self):
        cfg = self.window.cfg
        if cfg.law.source==CONTINUOUS:
            law = getattr(self.window.pipe,"current_law",None)
            if law is not None:
                return replace(cfg,law=law)
        return cfg

    def _proposal(self):
        w = self.window
        f = getattr(w.pipe,"last",None)
        if f is None:
            raise ValueError("Démarrer une source IQ")
        cfg = w.cfg
        rate = self._value("rate",f.fs/cfg.factor)
        if not 0<rate<=f.fs:
            raise ValueError("Débit demandé hors du domaine de A")
        factor = round(f.fs/rate)
        if not 1<=factor<=10000:
            raise ValueError("Décimation hors limites")
        n = round(self._value("coherent")*f.fs/factor) if self.fields["coherent"].text().strip() else cfg.b.n
        overlap = min(n-1,round(cfg.b.overlap*n/cfg.b.n))
        return replace(cfg,factor=factor,b=replace(cfg.b,n=n,overlap=overlap))

    def _channel(self):
        def update():
            cfg = self._proposal()
            if cfg.factor!=self.window.cfg.factor:
                self.window.digital(cfg)
            elif cfg!=self.window.cfg:
                self.window.configure(cfg)
            self._active_grid = None
            self.refresh()
        self.window.guard(update)

    def _sync_live(self,f):
        """Only refresh fields when the corresponding receiver setting changes."""
        w = self.window
        cfg,session = w.cfg,id(w.pipe)
        law = cfg.law
        if self._active_law!=(session,law):
            self._active_law = session,law
            kind = (KINDS[5] if law.source==CONTINUOUS else KINDS[4] if law.source=="Antrack" else
                    KINDS[3] if law.table else KINDS[2] if law.slope else
                    KINDS[1] if law.q or law.bias else KINDS[0])
            with C.QSignalBlocker(self.kind), C.QSignalBlocker(self.fields["q"]), C.QSignalBlocker(self.fields["slope"]):
                self.kind.setCurrentText(kind)
                self.fields["q"].setText("" if law.table else str(law.q+law.bias))
                self.fields["slope"].setText(str(law.slope))
        key = (session,f.fs if f else None,cfg.factor,cfg.b)
        if self._active_grid!=key:
            self._active_grid = key
            with C.QSignalBlocker(self.fields["rate"]), C.QSignalBlocker(self.fields["coherent"]):
                self.fields["rate"].setText(str(f.fs/cfg.factor) if f else "")
                self.fields["coherent"].setText(str(cfg.b.n*cfg.factor/f.fs) if f else "")

    def _marker(self):
        pick = self.window.pick
        if pick and pick.get("a_hz") is not None:
            self.fields["center"].setText(str(pick["a_hz"]))
        else:
            self._message("Placer d’abord un repère dans A")

    def _choose_file(self):
        label = "SIGPROC (*.fil)" if self.active==PULSAR else "Journal WSJT-X (*)"
        path = W.QFileDialog.getOpenFileName(self.window,"Données de mesure",filter=label)[0]
        if path:
            self.path.setText(path)

    def _witness(self):
        path = W.QFileDialog.getOpenFileName(self.window,"Témoin OFF",str(self.window.sessions),"Session (session.json)")[0]
        if path:
            self.fields["witness"].setText(path)

    def _astro_inputs(self,entry):
        return entry not in (JOURNAL,FIL,DEMO)

    def _span(self,whole=False):
        w = self.window
        p = w.pipe
        f = getattr(p,"last",None)
        entry = self.entry.currentText()
        if not f or f.stream in ("F","B") or w.mode in ("Relecture F","Relecture B"):
            raise ValueError("Aucun IQ A disponible. Démarrer A ou ouvrir une session A.")
        if entry in (PICK,ASSOCIATE):
            if not w.pick:
                raise ValueError("Tracer une sélection dans le waterfall A")
            return w.pick["start"],w.pick["stop"],w.pick["segment"]
        tail = calc.archive_tail(w.reader,f) if entry==ARCHIVE else calc.retained(p)
        if not tail:
            raise ValueError("Plage A indisponible. Ouvrir une session A ou choisir le tampon.")
        a,b,seg = tail
        if whole:
            return tail
        requested = self._value("duration")
        n = round(requested*f.fs)
        if requested<=0 or n<1:
            raise ValueError("Choisir une durée positive")
        if n>b-a:
            raise ValueError(f"{num(requested,6)} s demandées, seulement {num((b-a)/f.fs,6)} s disponibles. "
                             "Prendre la plage disponible ou ouvrir une session A.")
        return b-n,b,seg

    def _use_available(self):
        def use():
            a,b,_ = self._span(True)
            self.duration.setText(str((b-a)/self.window.pipe.last.fs))
        self.window.guard(use)

    def _weight_editor(self):
        from .research_ui import WeightList
        def choose():
            a,b,_ = self._span()
            factor = 2 if self.fields["holdout"].isChecked() else 1
            editor = WeightList((b-a)/self.window.pipe.last.fs/factor,self._value("chunk"),self.weights)
            token = self._token()
            def store():
                nonlocal token
                if token==self._token():
                    self.weights = editor.values()
                    token = self._token()
                    self.refresh()
                else:
                    self._message("Plage ou réglages modifiés. Rouvrir les poids.")
                    dock.close()
            dock = self.window.inspect_widget("Poids des spectres comparés",editor,side="B")
            editor.model.dataChanged.connect(store)
            editor.action.clicked.connect(dock.close)
        self.window.guard(choose)

    def _long(self):
        from .research_ui import reduction
        self.window.guard(lambda:reduction(self.window))

    def _display_origin(self,entry):
        if entry in (FIL,JOURNAL,DEMO):
            return entry
        w = self.window
        provenance = w.reader.manifest.get("provenance") if w.reader else None
        return f"{entry} · {w.mode}" + (f" · {provenance}" if provenance else "")

    def _readiness(self,off_capture=False):
        w = self.window
        entry = self.entry.currentText()
        if entry==DEMO:
            return None
        if entry in (JOURNAL,ASSOCIATE,FIL) and not self.path.text().strip():
            raise ValueError("Choisir le fichier de mesure")
        if entry in (JOURNAL,ASSOCIATE):
            try:
                datetime.strptime(self.fields["date"].text(),"%Y-%m-%d")
            except ValueError as exc:
                raise ValueError("Date UTC du journal requise au format AAAA-MM-JJ") from exc
        if self.active==PULSAR:
            if self._value("period")<=0 or self._value("dm")<0:
                raise ValueError("Indiquer période apparente et DM")
        if not self._astro_inputs(entry):
            return None
        a,b,seg = self._span()
        cfg,f = self._cfg(),w.pipe.last
        if entry in (PICK,ASSOCIATE):
            if w.reader:
                ok,why = w.reader.availability(a,b,segment=seg)
                if not ok:
                    raise ValueError(why)
            else:
                tail = calc.retained(w.pipe)
                if not tail or seg!=tail[2] or a<tail[0] or b>tail[1]:
                    raise ValueError("Sélection lacunaire ou hors tampon. Ouvrir la session A.")
            if w.pick.get("view","A")!="A" and self.active not in (EXPLORE,DSN):
                raise ValueError("Sélectionner la plage dans le waterfall A")
        if self.active==DSN:
            calc.preflight_search(f,a,b,calc.search_config(cfg),self.fields["holdout"].isChecked())
            if min(self._value("step",1),self._value("span"),self._value("chunk"))<=0:
                raise ValueError("Choisir un pas, une bande et un tronçon strictement positifs")
        if self.active in (HI,EXPLORE,ECHO) and b-a<cfg.a.n:
            raise ValueError("Élargir la plage à une FFT A complète")
        if self.active in (HI,FLUX) and f.meta.get("agc"):
            raise ValueError("AGC actif. Choisir une plage à gain stable.")
        if self.active==HI and not off_capture:
            calc.validate_off(self.reference,f,cfg,w.rf,a,b)
        return a,b,seg

    def _request(self,off_capture=False):
        span = self._readiness(off_capture)
        if span is None:
            return None
        entry = self.entry.currentText()
        reader = self.window.reader if entry!=RECENT else None
        return calc.freeze(self.window.pipe,reader,span)

    def _options(self,request,cfg):
        mode = self.active
        s = dict(entry=self.entry.currentText(),target=self._target_record())
        if s["entry"]==DEMO:
            return s
        if s["entry"] in (JOURNAL,ASSOCIATE,FIL):
            s["path"] = self.path.text().strip()
        if mode==DSN:
            s.update(span=self._value("span"),step=self._value("step",request.frame.fs/cfg.factor/cfg.b.n/20),
                     holdout=self.fields["holdout"].isChecked(),witness=self.fields["witness"].text().strip(),
                     weights=self.weights.copy(),chunk=self._value("chunk"))
        elif mode==FLUX:
            s.update(band=self._value("band",0.),seconds=self._value("seconds",0.))
        elif mode==HI:
            s.update(rest=self._value("rest"),line_offset=self._value("line_offset"),
                     width=self._value("width"),masks=self.fields["masks"].text())
        elif mode==PULSAR:
            s.update(period=self._value("period"),dm=self._value("dm"),trial=self._value("trial"),
                     masks=self.fields["masks"].text())
            for key in ("channels","average","bins","subints"):
                s[key] = self._value(key,integer=True)
        elif mode==ECHO:
            if s["entry"] in (JOURNAL,ASSOCIATE):
                s.update(date=self.fields["date"].text(),cycle=self._value("cycle",integer=True))
            if request:
                s.update(center=self._value("center"),width=self._value("width"),outer=self._value("outer"))
        elif mode==EXPLORE:
            t = ((request.start-request.frame.origin)+(request.stop-request.start-1)/2)/request.frame.fs
            if self.fields["center"].text().strip():
                center = self._value("center")
            elif cfg.law.valid(t) and (cfg.law.source!=CONTINUOUS or cfg.law.table):
                center = float(cfg.law.evaluate(t)[0])
            else:
                raise ValueError("Renseigner le centre dans A, loi indisponible à cette date")
            s.update(center=center,width=self._value("width",.4*request.frame.fs/cfg.factor))
        return s

    def _token(self):
        w = self.window
        p = getattr(w,"pipe",None)
        f = getattr(p,"last",None)
        values = self._values()
        # The effective processing configuration is included below. A field
        # being edited or refreshed is not a new DSP revision.
        for key in LIVE_FIELDS:
            values.pop(key,None)
        basis = (self.generation,self.target.currentText(),values,self.weights.copy())
        if values["entry"] in (JOURNAL,FIL,DEMO):
            return basis
        cfg = (w.cfg.b,w.cfg.factor,w.cfg.law,w.cfg.dc,w.cfg.balance) if self.active==DSN else w.cfg
        return basis+(id(p),getattr(p,"revision",None),calc.signature(f) if f else None,cfg,w.rf)

    def _message(self,text):
        self.window.notice.setText(text)
        self.status.setText(text)

    def _work(self,job,display,*,standalone=False):
        if self.busy:
            return
        w = self.window
        token = self._token()
        task = Task(w,job)
        self.busy = True
        self.failure = None
        self.refresh()
        w.jobs.append(task)
        def done(value):
            if not standalone and token!=self._token():
                w.notice.setText("Résultat de la source ou révision précédente écarté")
            else:
                w.guard(lambda:display(value))
        def finish():
            if task in w.jobs:
                w.jobs.remove(task)
            self.busy = False
            self.refresh()
            task.deleteLater()
        task.result.connect(done)
        def problem(text):
            w.notice.setText("⚠ "+text)
            self.failure = token,text
        task.problem.connect(problem)
        task.finished.connect(finish)
        task.start()

    def hold_off(self):
        def store():
            request = self._request(True)
            cfg,rf = self.window.cfg,self.window.rf
            def show(f):
                if f.meta.get("agc") or f.center is None:
                    raise ValueError("OFF invalide, gain fixe et centre réel requis")
                self.reference = f,cfg.a,rf
                self.window.off_frame = self.reference
                self.window.notice.setText("OFF mémorisé. Choisir maintenant la plage ON.")
            self._work(request.read,show)
        self.window.guard(store)

    def primary(self):
        if self.busy:
            return
        if self.result_visible():
            return self.export_result()
        if self.body.currentWidget() is not self.pages[self.search_page]:
            return self.show_page(self.search_page)
        def launch():
            request = self._request()
            cfg,rf = self._cfg(),self.window.rf
            mode,off = self.active,self.reference
            params = self._options(request,cfg)
            origin = self._display_origin(params["entry"])
            if request:
                origin += f" · [{request.start}, {request.stop}[ · {request.segment}"
            self._work(lambda:calc.calculate(mode,origin,request,cfg,rf,params,off),self._publish)
        self.window.guard(launch)

    def _replace_result(self,result):
        self.result = result

    def _detach(self,result):
        self.window.inspect_widget(result.mode,ResultView(result,self._save),side="B")

    def _publish(self,result):
        if self.view is not None:
            self.body.removeTab(self.body.indexOf(self.view))
            self.view.deleteLater()
        self.result = result
        self.result_token = self._token()
        self.view = ResultView(result,self._save,self._detach,self._replace_result)
        self.body.addTab(self.view,"Résultat")
        self.body.setCurrentWidget(self.view)
        self.window.notice.setText("Mesure terminée · "+result.origin)

    def _save(self,result):
        name = W.QFileDialog.getExistingDirectory(self.window,"Exporter la mesure",str(self.window.sessions))
        if name:
            self._work(lambda:result.export(name),
                       lambda path:self.window.notice.setText("Résultat exporté · "+str(path)),standalone=True)

    def export_result(self):
        if not self.result:
            raise ValueError("Aucun résultat dans le mode actif. Utiliser une capture graphique.")
        self._save(self.result)


    def _visible(self,field,visible):
        field.setVisible(visible)
        label = field.parentWidget().layout().labelForField(field)
        if label:
            label.setVisible(visible)

    def _prediction(self,f,cfg):
        from .aim import prediction
        from .live import pointing_summary
        target = self._target_record()
        nominal = target.get("hz")
        epoch = target.get("epoch")
        if not epoch and target.get("start_utc_s") is not None:
            epoch = datetime.fromtimestamp(target["start_utc_s"],timezone.utc).isoformat()
        text = f"Nominale {num(nominal,5)} Hz · {target.get('source') or 'source non précisée'}"
        text += f"\nÉpoque {epoch or 'inconnue'} · incertitude {num(target.get('uncertainty_hz'),6)} Hz"
        if target.get("end_utc_s") is not None:
            text += " · fin "+datetime.fromtimestamp(target["end_utc_s"],timezone.utc).isoformat()
        if f is None:
            return text+"\nEn attente de A"
        time = f.meta.get("time") or {}
        text += "\n"+("UTC qualifiée" if time.get("time_domain")=="utc_qualified" else "UTC non qualifiée")
        if self.window.cfg.law.source==CONTINUOUS or self.target.currentText()=="Antrack":
            text += " · "+pointing_summary(f)
        law = cfg.law
        if law.table:
            last = law.table[-1][0]
            text += f"\n{law.source} · de {num(law.table[0][0])} à {num(last)} s"
        if law.valid_until is not None:
            text += " · échéance "+num(law.valid_until)+" s"
        if law.source==CONTINUOUS and not law.table:
            return text+"\n"+(self.window.pipe.reason or "Attente des deux points datés suivants")
        if law.valid(f.t0):
            q = float(law.evaluate(f.t0)[0])
            text += f"\nLoi active au site {num(self.window.rf.sky(q),5)} Hz · t {num(f.t0)} s"
        text += "\n"+prediction(f,self.window.rf,cfg).replace(".",",")
        return text

    def _shortcuts(self,f,cfg,entry):
        law = cfg.law
        if self.uses_b():
            self._sync_live(f)
            if self.window.cfg.law.source==CONTINUOUS:
                label = "Antrack continu"
            elif law.table:
                label = "Antrack figé" if law.source=="Antrack" else "Table active"
            elif law.slope:
                label = ("Pente " if self.law.width()>=103 else "")+("+" if law.slope>0 else "")+num(law.slope,5)+" Hz/s"
            else:
                label = "Accord fixe" if law.q or law.bias else "Sans correction"
            self.suggest.setVisible(self.target.currentText() in self.suggestions.get(self.active,{}))
            self._visible(self.fields["q"],self.kind.currentText() in KINDS[1:3])
            self._visible(self.fields["slope"],self.kind.currentText()==KINDS[2])
            self.law.setText(self.law.fontMetrics().elidedText(label,C.Qt.ElideRight,
                               self.law.width()-14) if self.law.isVisible() else label)
            self.law.setToolTip(label+" · ouvrir le réglage Doppler")
            if f:
                rate = f.fs/cfg.factor
                self.band.setText(num(rate/1000,3)+" kéch/s" if rate>=1000 else num(rate,3)+" éch/s")
                self.band.setToolTip(f"Débit B {rate!r} éch/s · ouvrir les réglages de bande")
            else:
                self.band.setText("Débit B —")
            if self.body.currentWidget() is self.pages["Doppler"]:
                self.prediction.setText(self._prediction(f,cfg))
        else:
            self.law.setText("B hors mesure")
            self.law.setToolTip("Voir le canal B sans changer l’entrée de mesure")
            self.band.setText({DEMO:"Simulation",FIL:"SIGPROC",JOURNAL:"Journal",
                               ASSOCIATE:"Cycle + A"}.get(entry,"IQ A"))
            self.band.setToolTip("Choisir l’entrée de mesure")
        self.details.setText("Détails DSP" if self.uses_b() else "Paramètres")
        if f and self.body.currentWidget() is self.pages["Avancé"]:
            fft = cfg.b if self.uses_b() else cfg.a
            rate = f.fs/cfg.factor if self.uses_b() else f.fs
            useful = rate*(.8 if self.uses_b() and cfg.factor>1 else 1.)
            self.metrics.setText(f"Débit {num(rate,6)} éch/s · bande numérique utile {num(useful)} Hz\n"
                                 f"N {fft.n} · K {fft.n*fft.pad} · {fft.window} · recouvrement {fft.overlap} points\n"
                                 f"Durée {num(fft.n/rate,7)} s · pas temporel {num((fft.n-fft.overlap)/rate,7)} s\n"
                                 f"RBW {num(rate/fft.n,7)} Hz · grille {num(rate/(fft.n*fft.pad),7)} Hz · "
                                 f"ENBW {num(resolution(rate,fft).enbw,7)} Hz")
            if self.uses_b():
                try:
                    proposal = self._proposal()
                    fs = f.fs/proposal.factor
                    self.preview.setText(f"D = {proposal.factor} · {num(fs,6)} éch/s · "
                                         f"N = {proposal.b.n} · durée {num(proposal.b.n/fs,6)} s")
                except (ValueError,OverflowError,ZeroDivisionError):
                    self.preview.setText("Vérifier la durée FFT et le débit demandé.")
        elif f is None:
            self.metrics.setText("Débit A inconnu. Démarrer une source pour les valeurs FFT.")

    def refresh(self,*_):
        if self._building or not self.active:
            return
        w = self.window
        f = getattr(getattr(w,"pipe",None),"last",None)
        entry = self.entry.currentText()
        cfg = self._cfg()
        self._shortcuts(f,cfg,entry)
        if not self.uses_b():
            for key,field in self.fields.items():
                if key not in ("entry","duration","path"):
                    self._visible(field,entry!=DEMO)
        requested = entry in (RECENT,ARCHIVE)
        self._visible(self.duration,requested)
        self.range_row.setVisible(requested or entry==PICK)
        self.use_available.setVisible(requested)
        if self.active in (PULSAR,ECHO):
            self.path_row.setVisible(entry in (JOURNAL,ASSOCIATE,FIL))
        if self.active==ECHO:
            for field in ("date","cycle"):
                self._visible(self.fields[field],entry in (JOURNAL,ASSOCIATE))
            for field in ("center","width","outer"):
                self._visible(self.fields[field],entry not in (JOURNAL,DEMO))
        if self.active==PULSAR:
            for key in ("channels","average"):
                self._visible(self.fields[key],self._astro_inputs(entry))
        if self.active==DSN:
            reader = w.reader
            closed = (reader and not reader.incomplete and w.mode=="Relecture A" and w.sessions in reader.path.parents
                      and any(p["product"]=="A" for p in reader.parts))
            self.long_run.setEnabled(bool(closed) and not self.busy)
            self.long_state.setText("Reprise disponible · session A close" if closed else
                                    "Intégration longue · ouvrir une session A close du dossier sessions")
        description = self._display_origin(entry)
        if entry==DEMO:
            description += " · exemple indépendant de la sélection et des réglages"
        if self._astro_inputs(entry):
            try:
                a,b,seg = self._span(True)
                description += f" · {num((b-a)/f.fs,6)} s · [{a}, {b}[ · {seg}"
            except ValueError:
                pass
        self.origin.setText(description)
        why = ""
        try:
            self._readiness()
        except (ValueError,TypeError,OverflowError) as exc:
            why = str(exc)
        if self.active==HI:
            self.save_off.setVisible(entry!=DEMO)
            self.hi_status.setVisible(entry!=DEMO and not why)
            self.hi_status.setText(why or "OFF compatible · ON disponible")
            self.hi_status.setStyleSheet("color:#ffc874" if why else "color:#74dfc9")
            self.save_off.setEnabled(bool(f) and not self.busy and not f.meta.get("agc"))
        ready = "Prêt · "+description
        if self.active==DSN and f:
            planned = calc.search_config(cfg).b
            ready = (f"Recherche sur copie de A · N = K = {planned.n} · {planned.window} · "
                     f"{num(planned.n*cfg.factor/f.fs,6)} s cohérentes · sans recouvrement · 11 pentes dont zéro")
        if self.failure and self.failure[0]!=self._token():
            self.failure = None
        failed = self.failure[1] if self.failure else ""
        self.status.setVisible(self.busy or bool(why or failed) or self.active==DSN)
        self.status.setText("Calcul en cours…" if self.busy else (why or failed or ready))
        self.status.setStyleSheet("color:#ffca80" if why or failed else "color:#74dfc9")
        form = self.body.currentWidget() is self.pages[self.search_page]
        self.action.setEnabled(not self.busy and (not form or not why))
        self.action.setToolTip("Exporter les tableaux et la fiche de la mesure" if self.result_visible()
                               else why or failed or ready)
        self.action.setText("Calcul…" if self.busy else "Exporter…" if self.result_visible() else
                            ACTIONS[self.active]+("" if form else "…"))
        if self.result and self.view:
            previous = "Résultat antérieur · " if self.result_token!=self._token() else ""
            self.view.source.setText(previous+self.result.origin)
