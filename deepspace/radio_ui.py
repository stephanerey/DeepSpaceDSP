"""Inspecteur de réception non modal et raccourcis du cadran A.

Toute modification du flux est une intention remise au contrôleur central.
L’inventaire est partagé. Seul un sondage explicite ouvre le récepteur hors flux.
"""
from collections import deque
from copy import deepcopy
from decimal import Decimal
from functools import partial
import json
from queue import Empty, Queue
from threading import Thread

from PyQt5 import QtCore as C, QtWidgets as W
from . import adapters
from .discovery import inventory, live
from .radio import items, merged, put, validate


def _plain(value):
    if value is None:
        return "—"
    if isinstance(value,bool):
        return "Actif" if value else "Inactif"
    if isinstance(value,float):
        return (str(int(value)) if value.is_integer() else format(Decimal(str(value)),"f")).replace(".",",")
    return str(value)


def _fmt(key, value, compact=False):
    if value is None:
        return "—"
    if key=="agc":
        return "AGC" if value else "Manuel"
    if key=="gain":
        return _plain(value)+" dB"
    if key in ("fs","bandwidth","center"):
        factor, prefix = (1e6,"M") if value>=1e6 else (1e3,"k") if value>=1000 else (1,"")
        unit = "éch/s" if key=="fs" else "Hz"
        number = f"{value/factor:.5f}".rstrip("0").rstrip(".").replace(".",",")
        name = "BP " if compact and key=="bandwidth" else ""
        return f"{name}{number} {prefix}{unit}"
    return _plain(value)


def _label(text):
    label = W.QLabel(text)
    label.setTextFormat(C.Qt.PlainText)
    label.setWordWrap(True)
    return label


def _button(name,text,action):
    btn = W.QPushButton(text)
    btn.setObjectName(name)
    btn.clicked.connect(action)
    return btn


class Number(W.QLineEdit):
    """Saisie sans écrêtage. Les flèches suivent le pas de la plage courante."""
    stepped = C.pyqtSignal()

    def __init__(self,key,field,value):
        super().__init__("" if value is None else _plain(value))
        self.key, self.field = key, field
        self.setPlaceholderText("Non relu")

    def read(self):
        return validate(self.key,self.text().strip().replace(",","."),self.field)

    def keyPressEvent(self,event):
        if event.key() in (C.Qt.Key_Up,C.Qt.Key_Down):
            try:
                current = self.read()
                step = next((s for lo,hi,s in self.field["ranges"] if lo<=current<=hi),0) or 1
                value = current + (step if event.key()==C.Qt.Key_Up else -step)
                self.setText(_plain(validate(self.key,value,self.field)))
                self.stepped.emit()
            except (ValueError,TypeError,OverflowError) as exc:
                W.QToolTip.showText(self.mapToGlobal(self.rect().bottomLeft()),str(exc),self)
            return
        super().keyPressEvent(event)


def _editor(key,field,value,on_edit):
    options = field["options"]
    if options or key=="agc":
        box = W.QComboBox()
        options = [False,True] if key=="agc" else options
        names = ["Manuel","Automatique"] if key=="agc" else field["names"]
        for i, v in enumerate(options):
            label = names[i] if i<len(names) and names[i] else _fmt(key,v)
            box.addItem(label,v)
        exact = next((i for i,v in enumerate(options) if str(v)==str(value)), -1)
        if exact<0:
            box.insertItem(0,_fmt(key,value),value)
            exact = 0
        box.setCurrentIndex(exact)
        box.activated.connect(lambda: on_edit(box))
        if key in ("fs","bandwidth") and field["ranges"]:
            box.setEditable(True)
            box.setInsertPolicy(W.QComboBox.NoInsert)
            box.setCompleter(None)
            def read():
                text = box.currentText()
                if text == box.itemText(box.currentIndex()):
                    return box.currentData()
                return text.replace(",",".").strip()
        else:
            read = box.currentData
    elif field["type"]=="bool":
        box = W.QCheckBox()
        box.setStyleSheet("QCheckBox::indicator {width:15px;height:15px;border:1px solid #6f96af;"
                          "border-radius:3px;} QCheckBox::indicator:checked {background:#148d89;}")
        if value is None:
            box.setCheckState(C.Qt.PartiallyChecked)
        else:
            box.setChecked(bool(value))
        def explain(state):
            box.setText({C.Qt.Checked:"Activé",C.Qt.Unchecked:"Désactivé",
                         C.Qt.PartiallyChecked:"Non relu"}[state])
        explain(box.checkState())
        box.stateChanged.connect(explain)
        box.clicked.connect(lambda: on_edit(box))
        read = box.isChecked
    elif field["type"] in ("int","float"):
        box = Number(key,field,value)
        box.stepped.connect(lambda: on_edit(box))
        read = box.read
    else:
        box = W.QLineEdit(value or "")
        box.setMaxLength(4096)
        read = box.text
    line = box.lineEdit() if isinstance(box,W.QComboBox) else box
    if isinstance(line,W.QLineEdit):
        line.textEdited.connect(lambda: on_edit(box,"typing"))
        line.editingFinished.connect(lambda: on_edit(box,"finished"))
    box.setObjectName("radio."+key)
    box.setMinimumWidth(84)
    box.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Fixed)
    tip = [field["name"]+" · "+key,field["description"]]
    for lo,hi,step in field["ranges"]:
        tip.append(f"{_plain(lo)} à {_plain(hi)} {field['units']}"+(f" · pas {_plain(step)}" if step else ""))
    if field.get("options"):
        tip.append("Valeurs · "+", ".join(map(str,field["options"])))
    box.setToolTip("\n".join(filter(None,tip)))
    box.setAccessibleName(field["name"])
    return box, read


class QuickControls(W.QWidget):
    """Boutons compacts. Le menu est bâti à la demande sur les capacités courantes."""
    def __init__(self,owner,parent):
        super().__init__(parent)
        self.setObjectName("radioQuick")
        self.owner = owner
        self.buttons = {}
        line = W.QHBoxLayout(self)
        line.setContentsMargins(0,0,0,0)
        line.setSpacing(4)
        for key in ("fs","bandwidth","gain","agc"):
            btn = W.QToolButton()
            btn.setObjectName("quick."+key)
            btn.setFocusPolicy(C.Qt.StrongFocus)
            btn.setCursor(C.Qt.PointingHandCursor)
            btn.setPopupMode(W.QToolButton.InstantPopup)
            btn.setToolButtonStyle(C.Qt.ToolButtonTextOnly)
            menu = W.QMenu(btn)
            menu.aboutToShow.connect(lambda k=key:self._menu(k))
            btn.setMenu(menu)
            btn.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Fixed)
            btn.setMaximumHeight(29)
            line.addWidget(btn,{"fs":10,"bandwidth":12,"gain":8,"agc":7}[key])
            self.buttons[key] = btn
        self.message = _label("Lecture des capacités…")
        line.addWidget(self.message)
        self.render()

    def _menu(self,key):
        menu = self.buttons[key].menu()
        menu.clear()
        field = self.owner.fields.get(key)
        if not field:
            return
        token = self.owner.generation,self.owner.revision
        def request(value):
            if token==(self.owner.generation,self.owner.revision) and value!=self.owner.values.get(key):
                self.owner.send({key:value})
        for value in ([False,True] if key=="agc" else field["options"]):
            action = menu.addAction(_fmt(key,value))
            action.triggered.connect(lambda checked=False,v=value:request(v))
        if key!="agc" and field["ranges"]:
            action = W.QWidgetAction(menu)
            widget = W.QWidget()
            row = W.QHBoxLayout(widget)
            edit = Number(key,field,self.owner.values.get(key))
            edit.setObjectName("quickEdit."+key)
            def apply():
                try:
                    value = edit.read()
                except (ValueError,TypeError,OverflowError) as error:
                    W.QToolTip.showText(edit.mapToGlobal(edit.rect().bottomLeft()),str(error),edit)
                    return
                menu.close()
                request(value)
            row.addWidget(edit)
            row.addWidget(W.QLabel(field["units"]))
            edit.setToolTip("Entrée ou flèches ↑ ↓ pour transmettre")
            edit.returnPressed.connect(apply)
            edit.stepped.connect(apply)
            action.setDefaultWidget(widget)
            menu.addAction(action)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.render()

    def render(self):
        for key,btn in self.buttons.items():
            value = self.owner.values.get(key)
            field = self.owner.fields.get(key)
            btn.setVisible(bool(field))
            if not field:
                continue
            locked = key=="gain" and self.owner.gain_locked()
            btn.setEnabled(self.owner.active and not locked and not self.owner.busy)
            label = _fmt(key,value,compact=self.width()>460)
            if key=="gain" and self.width()>480:
                label = "Gain "+label
            elif key=="agc" and value and self.width()>510:
                label = "AGC actif"
            btn.setText(label+("  ▾" if self.width()>480 and not locked else ""))
            tip = f"{field['name']} · {_plain(value)} {field['units']}"
            btn.setToolTip(tip+("\nPasser en mode manuel pour régler le gain" if locked else ""))
            btn.setAccessibleName(tip)
        self.message.setVisible(not any(k in self.owner.fields for k in self.buttons))


class RadioInspector(W.QWidget):
    requested = C.pyqtSignal(object)
    startRequested = C.pyqtSignal(object)

    def __init__(self,parent,chain_widget):
        super().__init__(parent)
        self.setObjectName("radioInspector")
        self.setAttribute(C.Qt.WA_StyledBackground,True)
        self.setStyleSheet("QWidget#radioInspector {background:#091a28;} "
                           "QStackedWidget {background:#102236;}")
        self.quick = None
        self.owner = parent
        self.inventory = inventory()
        self.retired = deque(maxlen=32)
        self.session = None
        self.generation = 0
        self.jobs = Queue(maxsize=1)
        self.probing = False
        self.timer = C.QTimer(self)
        self.timer.setInterval(70)
        self.timer.timeout.connect(self._receive)
        outer = W.QVBoxLayout(self)
        line = W.QHBoxLayout()
        self.device = W.QComboBox()
        self.device.setObjectName("radio.device")
        self.device.setEditable(True)
        self.device.lineEdit().setPlaceholderText("Sélecteur SoapySDR")
        self.device.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Fixed)
        self.channel = W.QSpinBox()
        self.channel.setObjectName("radio.channel")
        self.channel.setPrefix("RX ")
        self.channel.setRange(0,255)
        self.detect = _button("radio.detect","Actualiser",self._detect)
        self.detect.setToolTip("Relancer la détection des récepteurs SoapySDR")
        self.probe = _button("radio.probe","Capacités",self._probe)
        line.addWidget(self.device,2)
        for widget in (self.channel,self.detect,self.probe):
            line.addWidget(widget)
        outer.addLayout(line)
        self.tabs = W.QTabWidget()
        self.tabs.setObjectName("radioTabs")
        self.pages = []
        for title in ("Radio","Gains","Options du pilote"):
            page = W.QScrollArea()
            page.setWidgetResizable(True)
            page.setFrameShape(W.QFrame.NoFrame)
            page.viewport().setObjectName("radioViewport")
            page.viewport().setStyleSheet("QWidget#radioViewport {background:#102236}")
            self.pages.append(page)
            self.tabs.addTab(page,title)
        self.chain = chain_widget
        self.tabs.addTab(chain_widget,"Chaîne RF")
        self.raw = W.QPlainTextEdit()
        self.raw.setReadOnly(True)
        self.raw.setObjectName("radioDiagnostic")
        self.tabs.addTab(self.raw,"Diagnostic")
        outer.addWidget(self.tabs)
        self.status = _label("")
        self.status.setObjectName("radioStatus")
        self.status.setStyleSheet("color:#b6edfd; padding:6px; background:#123049")
        outer.addWidget(self.status)
        bottom = W.QHBoxLayout()
        self.refresh = _button("radio.refresh","Relire les valeurs",lambda:self.send({}))
        self.undo = _button("radio.cancel","Annuler",lambda:self.cancel())
        self.start = _button("radio.start","Démarrer SoapySDR",self._start)
        self.restart = _button("radio.restart","Redémarrer SoapySDR",self._start)
        bottom.addWidget(self.refresh)
        bottom.addStretch()
        for widget in (self.undo,self.start,self.restart):
            bottom.addWidget(widget)
        outer.addLayout(bottom)
        self.set_source({},False)
        self.tabs.currentChanged.connect(self._buttons)
        self.device.currentTextChanged.connect(self._changed)
        self.device.lineEdit().textEdited.connect(self._typed)
        self.inventory.changed.connect(self._devices)
        self.channel.valueChanged.connect(self._changed)
        self.channel.editingFinished.connect(self._channel_ready)

    def quick_controls(self,parent):
        if self.quick is None:
            self.quick = QuickControls(self,parent)
        return self.quick

    def show_chain(self):
        self.tabs.setCurrentWidget(self.chain)

    def show_diagnostic(self):
        self.tabs.setCurrentWidget(self.raw)

    def show_radio(self):
        self.tabs.setCurrentIndex(0)
        self._discover()

    def showEvent(self, event):
        super().showEvent(event)
        if self.tabs.currentIndex() == 0:
            self._discover()

    def _typed(self):
        self._manual = True

    def _discover(self):
        if not self.active and not self.probing:
            if not live(self.owner):
                self.inventory.request()
            self._devices()

    def _devices(self):
        if self.active or self.probing:
            return
        self.inventory.populate(self.device, keep_empty=self._manual or self._probed_device is not None)
        if live(self.owner):
            self.status.setText("Arrêter la réception avant de sonder un autre récepteur.")
        elif not self.fields or self.inventory.running or self.inventory.error or not self.inventory.devices:
            self.status.setText(self.inventory.message())
        else:
            self.status.setText("Capacités du canal lues · prêt à démarrer.")
        self._buttons()

    def gain_locked(self):
        return "agc" in self.fields and self.values.get("agc") is not False

    def set_source(self,settings,active):
        if self.session is not None:
            self.retired.append(self.session)
        self.generation += 1
        self.session, self.revision = None,-1
        self.settings = deepcopy(settings or {})
        self.active = bool(active and self.settings.get("name")=="SoapySDR")
        self.busy = self.active
        self.restart_patch = None
        self.confirmed = {}
        self._probed_device = None
        self._manual = False
        soapy = self.settings.get("soapy") or {}
        with C.QSignalBlocker(self.device), C.QSignalBlocker(self.channel):
            self.device.clear()
            self.device.setEditText(soapy.get("device",""))
            self.channel.setMaximum(max(255,soapy.get("channel",0)))
            self.channel.setValue(soapy.get("channel",0))
        self.fields, self.values = {},{}
        self.raw.clear()
        if not self.active:
            self.inventory.populate(self.device)
        self.status.setText("Ouverture · relecture en attente…" if self.active else
                            self.inventory.message())
        self._render()

    def _changed(self):
        if self.active:
            return
        self.generation += 1
        self.fields, self.values = {},{}
        self.raw.clear()
        self.restart_patch = None
        self.status.setText("Sélection modifiée · vérifier les capacités du canal.")
        if self._probed_device != self.device.currentText():
            self._probed_device = None
            self.channel.setMaximum(255)
        self._render()

    def _channel_ready(self):
        if not self.active and self._probed_device is not None and not self.fields:
            self._probe()

    def _job(self,job):
        if self.active or self.probing:
            return
        self.probing = True
        self.status.setText("Lecture du pilote en cours…")
        self._buttons()
        revision, queue = self.generation,self.jobs
        def run():
            try:
                queue.put_nowait((revision,job(),None))
            except Exception as exc:
                queue.put_nowait((revision,None,str(exc)))
        Thread(target=run,name="Soapy-probe",daemon=True).start()
        self.timer.start()

    def _detect(self):
        if not self.active and not self.probing and not live(self.owner):
            self.inventory.request(refresh=True)

    def _probe(self):
        if self.inventory.running or live(self.owner):
            return
        device, channel = self.device.currentText(), self.channel.value()
        self._job(lambda:adapters.soapy_capabilities(device,channel))

    def _receive(self):
        try:
            revision, result, error = self.jobs.get_nowait()
        except Empty:
            return
        self.timer.stop()
        self.probing = False
        self._buttons()
        if revision != self.generation or self.active:
            return
        if error:
            self.status.setText(error)
        else:
            self._probed_device = self.device.currentText()
            self._state(result,result["effective"],result)
            self.status.setText("Lecture hors flux · options globales et par canal modifiables en direct.")

    def _state(self,caps,actual,raw):
        self.fields = caps.get("fields",{})
        self.values = dict(items(actual))
        if caps.get("channels"):
            self.channel.setMaximum(caps["channels"]-1)
        self.raw.setPlainText(json.dumps(raw,indent=2,ensure_ascii=False,default=str))
        self._render()

    def update_state(self,ack):
        revision, session = ack["revision"],ack["session"]
        if (not self.active or session in self.retired or revision<=self.revision
                or self.session is not None and session!=self.session
                or self.session is None and revision!=0):
            return False
        self.revision, self.session, self.busy = revision,session,bool(ack.get("fatal"))
        self.restart_patch = ack["requested"] if ack.get("restart") else None
        if not self.restart_patch or ack.get("changed"):
            accepted = {}
            for key,value in items(ack.get("requested",{})):
                if key not in ack.get("rejected",{}) and "commande" not in ack.get("rejected",{}):
                    put(accepted,key,value)
            self.confirmed = merged(self.confirmed,accepted)
        key, fallback = self._resume_field
        self._state(ack["capabilities"],ack["effective"],ack)
        # Le verrou pendant la commande déplace le focus. Garder les flèches
        # sur le même réglage, sauf si l’opérateur a entre-temps changé de cible.
        editor = self.controls.get(key)
        if (editor is not None and editor.parentWidget().isVisible() and editor.isEnabled()
                and fallback is not None and fallback is W.QApplication.focusWidget()):
            editor.setFocus()
        message = ack.get("error") or ("Valeurs effectives relues" if revision else "Récepteur ouvert · valeurs relues")
        if ack.get("rounded"):
            req = dict(items(ack["requested"]))
            message += " · arrondi " + ", ".join(
                f"{k} {_plain(req.get(k))} → {_plain(v)}" for k,v in ack["rounded"].items())
        if self.gain_locked():
            message += " · passer en mode manuel pour régler le gain."
        self.status.setText(message)
        return True


    def _render(self):
        self._resume_field = None,None
        self.controls, self.readers, self.edited = {},{},set()
        proposed = dict(items(self.restart_patch or {}))
        layouts = []
        for page in self.pages:
            content = W.QWidget()
            content.setObjectName("radioPage")
            content.setStyleSheet("QWidget#radioPage {background:#102236}")
            grid = W.QGridLayout(content)
            grid.setColumnStretch(0,4)
            grid.setColumnStretch(1,4)
            grid.setColumnStretch(2,3)
            grid.setVerticalSpacing(9)
            grid.setAlignment(C.Qt.AlignTop)
            for column,label in enumerate(("PARAMÈTRE","CONSIGNE","VALEUR RELUE")):
                head = _label(label)
                head.setStyleSheet("color:#9dbdd3; font-size:11px; padding:4px 0")
                grid.addWidget(head,0,column)
            # Un refus synchrone peut survenir dans le signal de l'éditeur.
            previous = page.takeWidget()
            if previous is not None:
                previous.deleteLater()
            page.setWidget(content)
            layouts.append(grid)
        for key,field in self.fields.items():
            group = key.partition(".")[0]
            is_option = group in ("options","channel_options")
            grid = layouts[2 if is_option else 1 if group=="gains" else 0]
            current = self.values.get(key)
            editor, read = _editor(key,field,proposed.get(key,current),partial(self._edit,key))
            self.controls[key] = editor
            self.readers[key] = read
            row = grid.rowCount()
            name = field["name"]
            if is_option:
                name += "\n"+("Global" if group=="options" else f"RX {self.channel.value()}")+" · "+key.partition(".")[2]
            label = _label(name)
            label.setBuddy(editor)
            label.setToolTip(editor.toolTip())
            observed = _plain(current)
            if key in ("fs","bandwidth","center") and current is not None:
                whole,comma,fraction = observed.partition(",")
                observed = f"{int(whole):,}".replace(","," ")+comma+fraction
            if current is not None and field["units"]:
                observed += " "+field["units"]
            value = _label(observed)
            value.setTextInteractionFlags(C.Qt.TextSelectableByMouse)
            value.setStyleSheet("color:#afd0e3")
            value.setToolTip(observed)
            value.setObjectName("readback."+key)
            grid.addWidget(label,row,0)
            grid.addWidget(editor,row,1)
            grid.addWidget(value,row,2)
        for grid,text in zip(layouts,("Lecture des capacités requise","Aucun étage exposé",
                                      "Aucune option globale ou par canal annoncée")):
            if grid.rowCount()==1:
                grid.addWidget(_label(text),1,0,1,3)
        self._buttons()

    def _edit(self,key,editor,phase="choice"):
        # La perte de focus peut émettre editingFinished pendant un acquittement
        # ou le remplacement de toute la page. Seul un geste courant compte.
        if (self.controls.get(key) is not editor or not editor.isEnabled()
                or self.busy or self.probing or phase=="finished" and key not in self.edited):
            return
        if not self.active or phase=="typing":
            self.edited.add(key)
            self.status.setText("Saisie · Entrée ou changement de champ pour transmettre"
                                if self.active else "Réglages prévus au démarrage")
            self._buttons()
            return
        self.edited.discard(key)
        try:
            patch = self._patch([key])
        except (ValueError,TypeError,OverflowError) as error:
            self.cancel(f"{self.fields[key]['name']} · saisie invalide · {error}")
            return
        if patch:
            focused = editor.hasFocus()
            self.send(patch)
            if focused and self.busy:
                self._resume_field = key,W.QApplication.focusWidget()
        elif self.restart_patch:
            self.cancel()
        else:
            self.status.setText("Valeur inchangée")

    def _buttons(self):
        enabled = not self.busy and not self.probing
        radio = self.tabs.currentWidget()!=self.chain
        self.status.setVisible(radio)
        unavailable = self.inventory.running or live(self.owner)
        for widget in (self.detect,self.probe,self.device,self.channel):
            widget.setVisible(radio)
            busy = widget in (self.detect,self.probe) and unavailable
            widget.setEnabled(enabled and not self.active and not busy)
        self.refresh.setVisible(radio and self.active)
        self.refresh.setEnabled(enabled)
        self.undo.setVisible(radio and (not self.active or self.restart_patch is not None))
        self.undo.setEnabled(enabled and (bool(self.edited) or self.restart_patch is not None))
        self.start.setVisible(radio and not self.active)
        self.start.setEnabled(enabled and bool(self.fields) and not unavailable)
        self.restart.setVisible(radio and self.restart_patch is not None)
        self.restart.setEnabled(enabled)
        automatic = self.gain_locked()
        if "agc" in self.edited:
            automatic = self.readers["agc"]() is not False
        for key,widget in self.controls.items():
            manual = key=="gain" or key.startswith("gains.")
            option = key.startswith(("options.","channel_options."))
            widget.setEnabled(enabled and not (manual and automatic) and (self.active or not option))
        if self.quick is not None:
            self.quick.render()

    def _patch(self,keys):
        patch = {}
        for key in keys:
            if not self.controls[key].isEnabled():
                continue
            value = validate(key,self.readers[key](),self.fields[key])
            if value != self.values.get(key):
                put(patch,key,value)
        return patch

    def _start(self):
        if self.busy or self.probing or (not self.active and (self.inventory.running or live(self.owner))):
            return
        try:
            patch = self.restart_patch if self.active else self._patch(self.edited)
        except (ValueError,TypeError,OverflowError) as error:
            self.status.setText(str(error))
            return
        if patch is None:
            return
        # Un sondage n'est pas une consigne. Reprendre uniquement ce que
        # l'opérateur a demandé, sans écrire les valeurs par défaut du pilote.
        options = {}
        if self.active:
            options = {k:v for k,v in self.values.items() if k in
                       ("fs","center","bandwidth","agc","clock","antenna","ppm","gain")
                       and v is not None and k in self.fields}
            if options.get("agc"):
                options.pop("gain",None)
            # Une FI relue après arrondi peut être hors pas. Reprendre alors
            # la consigne acceptée, en conservant séparément la FI mesurée.
            if "center" in self.confirmed:
                options["center"] = self.confirmed["center"]
            if self.confirmed.get("gains") and not options.get("agc"):
                options.pop("gain",None)
                options["gains"] = deepcopy(self.confirmed["gains"])
        config = merged(options,patch)
        fs = config.get("fs",self.values.get("fs"))
        if fs is None or not 1<=fs<2**32 or round(fs/2000)>10000:
            self.status.setText("Débit requis dans les limites de la décimation.")
            return
        settings = deepcopy(self.settings)
        settings.update(name="SoapySDR",fs=fs,
                        soapy=dict(device=self.device.currentText(),channel=self.channel.value(),settings=config))
        self.startRequested.emit(settings)

    def send(self,patch):
        if self.active and not self.busy:
            self.requested.emit(patch)

    def pending(self,patch):
        self.busy = True
        text = ", ".join(f"{key} {_fmt(key,value)}" for key,value in items(patch))
        self.status.setText((text or "Relecture")+" · en attente…")
        self._buttons()

    def cancel(self,reason=""):
        self.busy = False
        self.restart_patch = None
        self._render()
        self.status.setText(reason or "Modification annulée")
