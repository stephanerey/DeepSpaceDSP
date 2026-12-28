"""Configuration explicite d'une source directe et prévisualisation Pointing v1."""

import json
from dataclasses import replace
from math import isfinite
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from time import time

from PyQt5 import QtCore as C, QtNetwork as N, QtWidgets as W

from .adapters import BridgeClient, soapy_capabilities
from .discovery import inventory, live
from .dialogs import box
from .aim import prediction, tuning
from .live import _clock_anchor, open_live, pointing_law, pointing_summary
from .model import Law
from .tracking import CONTINUOUS
from .telemetry import CatalogueEntry, PointingHistory, PointingLines, json_message, references

__all__ = ["SourceDialog", "open_live", "pointing_law", "pointing_summary", "tracking_dialog"]


def _row(*widgets):
    line = W.QHBoxLayout()
    for widget in widgets:
        line.addWidget(widget)
    return line


def _field(value=None, prompt=""):
    widget = W.QLineEdit("" if value is None else str(value))
    widget.setPlaceholderText(prompt)
    widget.setToolTip(prompt)
    return widget


def _button(text, slot):
    button = W.QPushButton(text)
    button.setAutoDefault(False)
    button.clicked.connect(slot)
    return button


def _integer(value, low=1, high=65535):
    widget = W.QSpinBox()
    widget.setRange(low, high)
    widget.setValue(value)
    return widget


def _label(text):
    label = W.QLabel(text)
    label.setTextFormat(C.Qt.PlainText)
    label.setWordWrap(True)
    return label


def _tab(tabs, title):
    widget = W.QWidget()
    form = W.QFormLayout(widget)
    form.setFieldGrowthPolicy(W.QFormLayout.AllNonFixedFieldsGrow)
    if isinstance(tabs, W.QStackedWidget):
        tabs.addWidget(widget)
    else:
        tabs.addTab(widget, title)
    return form


def _readable(value):
    return "—" if value is None else str(value)


class SourceDialog(W.QDialog):
    def __init__(self, parent, settings):
        super().__init__(parent)
        settings = settings or {}
        self.setWindowTitle("Sources • Réception directe")
        self.resize(670, 565)
        layout = W.QVBoxLayout(self)
        self.name = box(["SDRBridge", "SoapySDR"], settings.get("name"))
        self.rate = _field(settings.get("fs", 2000000), "Débit nominal en paires par seconde")
        self.lo_error = _field(settings.get("lo_error_hz", 0.), "Borne totale des erreurs d’OL en Hz")
        layout.addLayout(_row(self.name, W.QLabel("Débit nominal (éch/s)"), self.rate,
                              W.QLabel("Erreur OL (Hz)"), self.lo_error))
        tabs = W.QTabWidget()
        layout.addWidget(tabs)
        self.receiver = W.QStackedWidget()
        tabs.addTab(self.receiver, "Récepteur")
        self._bridge_tab(_tab(self.receiver, ""), settings.get("bridge") or {})
        self._soapy_tab(_tab(self.receiver, ""), settings.get("soapy") or {})
        self.receiver.setCurrentIndex(self.name.currentIndex())
        self.name.currentIndexChanged.connect(self.receiver.setCurrentIndex)
        self._pointing_tab(_tab(tabs, "Antrack"), settings.get("antrack") or {})
        self._context_tab(_tab(tabs, "Cible et référence"), settings)
        self.notice = _label("Le changement de source interrompt l’analyse en cours.")
        self.notice.setStyleSheet("color:#ffcc78")
        layout.addWidget(self.notice)
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
        self.open_button = buttons.button(W.QDialogButtonBox.Ok)
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.results = Queue(maxsize=1)
        self.job = False
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self._refresh)
        self.timer.start(250)
        self.finished.connect(lambda: self.listener.abort())
        self.finished.connect(self.timer.stop)
        self.inventory = inventory()
        self.inventory.changed.connect(self._devices)
        self.name.currentIndexChanged.connect(self._receiver_changed)
        self._receiver_changed()

    def _bridge_tab(self, form, bridge):
        form.addRow(_label("SDBU v2 • Écoute passive ou abonnement de lecture. "
                           "Le Bridge reste seul maître des réglages RF."))
        self.host = _field(bridge.get("host", "127.0.0.1"))
        self.port = _integer(bridge.get("port", 7355))
        form.addRow("Adresse locale et port UDP", _row(self.host, self.port))
        self.wire = box(["Automatique", "CS16", "CF32"], bridge.get("expected_format"))
        form.addRow("Paires I/Q", self.wire)
        self.subscribe = W.QCheckBox("S’abonner à une source déjà active • API native v1")
        sub = bridge.get("subscription") or {}
        self.subscribe.setChecked(bool(sub))
        form.addRow(self.subscribe)
        self.api = W.QWidget()
        inner = W.QFormLayout(self.api)
        self.server = _field(sub.get("host", "127.0.0.1"))
        self.api_port = _integer(sub.get("port", 47632))
        self.source = box([])
        self.profile = box([])
        for selector, key in [(self.source, "source_id"), (self.profile, "profile_id")]:
            selector.setEditable(True)
            selector.setEditText(sub.get(key, ""))
        self.revision = _integer(sub.get("profile_revision", 1), 1, 2147483647)
        self.profile.activated.connect(self._profile_selected)
        inner.addRow("Serveur TCP", _row(self.server, self.api_port))
        inner.addRow("Identifiant de source", self.source)
        inner.addRow("Profil et révision", _row(self.profile, self.revision))
        inner.addRow(_button("Découvrir les profils", self._discover))
        self.api.setEnabled(self.subscribe.isChecked())
        self.subscribe.toggled.connect(self.api.setEnabled)
        form.addRow(self.api)

    def _soapy_tab(self, form, soapy):
        values = soapy.get("settings", {})
        form.addRow(_label("Libérer le SDR dans le Bridge avant d’ouvrir le récepteur. "
                           "Capacités interroge le canal sélectionné."))
        self.device = box([])
        self.device.setEditable(True)
        self._manual = False
        self.device.lineEdit().textEdited.connect(self._typed)
        self.device.setEditText(soapy.get("device", ""))
        self.device.lineEdit().setPlaceholderText("driver=…,serial=…")
        self.channel = _integer(soapy.get("channel", 0), 0, max(256,soapy.get("channel", 0)))
        form.addRow("Sélecteur et canal", _row(self.device, self.channel))
        self.detect = _button("Actualiser", self._enumerate)
        self.detect.setToolTip("Relancer la détection des récepteurs SoapySDR")
        self.probe = _button("Capacités", self._probe)
        self.device_status = _label("")
        form.addRow(_row(self.detect, self.probe))
        form.addRow(self.device_status)
        self.options = {}
        for label, key in [("Centre demandé (Hz)", "center"), ("Bande analogique (Hz)", "bandwidth"),
                           ("Antenne", "antenna"), ("Horloge", "clock"), ("Gain (dB)", "gain")]:
            self.options[key] = _field(values.get(key), "Inchangé si vide")
            form.addRow(label, self.options[key])
        self.agc = box(["Inchangé", "Manuel", "AGC"])
        if "agc" in values:
            self.agc.setCurrentIndex(2 if values["agc"] else 1)
        form.addRow("Commande de gain", self.agc)
        self.saved_soapy = soapy
        form.addRow(_label("Gains par étage et options globales ou du canal dans Réglages SDR. "
                           "Aucune option du pilote n’est activée à l’ouverture."))
        self.capabilities = W.QPlainTextEdit()
        self.capabilities.setReadOnly(True)
        self.capabilities.setMaximumHeight(80)
        self.device.currentTextChanged.connect(self.capabilities.clear)
        self.channel.valueChanged.connect(self.capabilities.clear)
        form.addRow(self.capabilities)

    def _pointing_tab(self, form, cfg):
        self.enable = W.QCheckBox("Conserver le pointage lors de la réception • lecture seule")
        self.enable.setChecked(cfg.get("enabled", False))
        form.addRow(self.enable)
        self.address = _field(cfg.get("host", "127.0.0.1"))
        self.tcp = _integer(cfg.get("port", 8877))
        form.addRow("Pointing v1 TCP", _row(self.address, self.tcp))
        self.utc_error = _field(cfg.get("utc_error_s"), "Laisser vide si la datation n’est pas qualifiée")
        form.addRow("Incertitude UTC (s)", self.utc_error)
        self.cadence = _field(cfg.get("cadence_s", .5), "Inconnue si vide, alerte après 5 s")
        form.addRow("Période attendue (s)", self.cadence)
        form.addRow(_label("En renseignant ce champ, vous confirmez la qualification du temps Unix "
                           "annoncé par SDBU. Le temps périphérique seul reste relatif. "
                           "Activer la correction dans Sources → Suivi Antrack et marge RF."))
        self.listener = N.QTcpSocket(self)
        self.listener.readyRead.connect(self._receive)
        self.listener.errorOccurred.connect(lambda: self.notice.setText(self.listener.errorString()))
        self.history = PointingHistory()
        self.preview = W.QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("Prévu, consigne, retour, erreur et Doppler publiés par Antrack")
        self.frozen = W.QCheckBox("Geler l’aperçu")
        form.addRow(_row(_button("Écouter", self._listen), _button("Déconnecter", self.listener.abort),
                         self.frozen))
        self.age = _label("Aucune publication")
        form.addRow(self.age)
        form.addRow(self.preview)

    def _context_tab(self, form, settings):
        self.original = settings.get("target") or {}
        self.events = settings.get("reference_events", [])
        self.target = _field(self.original.get("name"), "Libre si non renseigné")
        self.hz = _field(self.original.get("hz"), "Fréquence émise au ciel")
        self.entry_info = _label("")
        self.reference_info = _label(f"{len(self.events)} événement(s) importé(s)")
        form.addRow("Cible", self.target)
        form.addRow("Fréquence (Hz)", self.hz)
        form.addRow(_button("Ouvrir une entrée de catalogue JSON…", self._load_target))
        form.addRow(self.entry_info)
        form.addRow(_label("Une saisie manuelle conserve la sélection initiale. Un journal de "
                           "référence ne donne aucune garantie de phase ou d’UTC."))
        form.addRow(_row(_button("Importer ReferenceEvent…", self._load_references),
                         _button("Sans journal", self._clear_references)))
        form.addRow(self.reference_info)

    def _clear_references(self):
        self.events = []
        self.reference_info.setText("Sans journal")

    def _load_references(self):
        path = W.QFileDialog.getOpenFileName(self, "Journal ReferenceEvent", "", "*.json *.jsonl")[0]
        if path:
            try:
                self.events = references(path)
                self.reference_info.setText(f"{len(self.events)} événement(s) • {Path(path).name}")
            except (ValueError, OSError) as exc:
                self.notice.setText(str(exc))

    def _load_target(self):
        path = W.QFileDialog.getOpenFileName(self, "Catalogue • entrée JSON", "", "*.json")[0]
        if path:
            try:
                entry = CatalogueEntry(**json_message(Path(path).read_text(encoding="utf-8-sig")))
                self.original = entry.record()
                self.target.setText(entry.name)
                self.hz.setText(str(entry.hz))
                self.entry_info.setText(f"Source {entry.source} • bande {entry.band or '—'} • "
                                        f"polarisation {entry.polarization or '—'}")
                entry.value_at(time())
            except (TypeError, ValueError, OSError) as exc:
                self.notice.setText(str(exc))

    def _async(self, job, callback):
        if self.job:
            return
        self.job = True
        self._devices()
        def context():
            return (self.name.currentText(),self.device.currentText(),self.channel.value(),
                    self.server.text(),self.api_port.value())
        initial = context()
        def current(result):
            if initial!=context():
                raise ValueError("Réponse ignorée · la source a changé")
            callback(result)
        queue = self.results
        self.notice.setText("Interrogation en cours…")

        def run():
            try:
                queue.put((current, job(), None))
            except Exception as exc:
                queue.put((callback, None, str(exc)))
        Thread(target=run, daemon=True).start()

    def _discover(self):
        endpoint = (self.server.text(), self.api_port.value())

        def read():
            with BridgeClient(*endpoint) as client:
                return client.discover()

        def apply(data):
            sources, profiles = data
            self.source.clear()
            self.profile.clear()
            self.source.addItems([s["source_id"] for s in sources])
            for item in profiles:
                if item.get("protocol") == "sdbu_v2":
                    self.profile.addItem(item["profile_id"], item)
            self._profile_selected()
        self._async(read, apply)

    def _profile_selected(self):
        item = self.profile.currentData()
        if item:
            self.revision.setValue(item["profile_revision"])
            if item.get("output_rate_sps"):
                self.rate.setText(str(item["output_rate_sps"]))

    def _typed(self):
        self._manual = True

    def _receiver_changed(self):
        if self.name.currentText() == "SoapySDR" and not live(self.parent()):
            self.inventory.request()
        self._devices()

    def _devices(self):
        active = live(self.parent())
        if not active and self.name.currentText() == "SoapySDR":
            self.inventory.populate(self.device, keep_empty=self._manual)
        self.device_status.setText("Arrêter la réception avant de sonder un autre récepteur."
                                   if active else self.inventory.message())
        enabled = not self.job and not self.inventory.running
        self.detect.setEnabled(enabled and not active)
        self.probe.setEnabled(enabled and not active)
        self.open_button.setEnabled(enabled)
        self.open_button.setToolTip(self.inventory.message() if self.inventory.running else "")

    def _enumerate(self):
        if not self.job and not live(self.parent()):
            self.inventory.request(refresh=True)

    def _probe(self):
        if self.inventory.running or live(self.parent()):
            return
        selector = self.device.currentText()
        channel = self.channel.value()
        def display(info):
            if (self.name.currentText()=="SoapySDR" and selector==self.device.currentText()
                    and channel==self.channel.value()):
                self.capabilities.setPlainText(json.dumps(info, ensure_ascii=False))
        self._async(lambda: soapy_capabilities(selector, channel),display)

    def _listen(self):
        self.listener.abort()
        self.lines = PointingLines()
        self.listener.connectToHost(self.address.text(), self.tcp.value())

    def _receive(self):
        try:
            for msg in self.lines.feed(bytes(self.listener.readAll())):
                self.history.add(msg)
                if not self.frozen.isChecked():
                    self.preview.setPlainText(json.dumps(msg, ensure_ascii=False, indent=2))
        except (ValueError, RecursionError) as exc:
            self.notice.setText(str(exc))
            self.listener.abort()

    def _refresh(self):
        if self.history.latest():
            state = self.history.at(time(), self._period())
            age = state["age_s"]
            detail = state["reason"] or ("âgé" if state["stale"] else "valide")
            age_text = "—" if age is None else f"{age:.2f} s"
            self.age.setText(f"{self.history.latest()['stream']} • {_readable(state['target'])} • "
                             f"{age_text} • {detail}")
        try:
            callback, result, error = self.results.get_nowait()
            self.job = False
            self._devices()
            if error:
                self.notice.setText(error)
            else:
                callback(result)
                self.notice.setText("Interrogation terminée")
        except Empty:
            pass
        except (TypeError, ValueError, KeyError) as exc:
            self.notice.setText(str(exc))

    def _validate(self):
        try:
            self.values()
            self.accept()
        except (ValueError, TypeError) as exc:
            self.notice.setText(str(exc))

    def _period(self):
        try:
            value = float(self.cadence.text().replace(",", "."))
        except ValueError:
            return None
        return value if value > 0 and isfinite(value) else None

    def values(self):
        name = self.name.currentText()
        fs = int(self.rate.text())
        if not 1 <= fs < 2**32 or round(fs/2000) > 10000:
            raise ValueError("Débit nominal hors limites de la décimation vers 2 kéch/s")
        bridge = dict(host=self.host.text(), port=self.port.value(), subscription=None,
                      expected_format=self.wire.currentText() if self.wire.currentIndex() else None)
        if self.subscribe.isChecked():
            source_id, profile_id = self.source.currentText(), self.profile.currentText()
            if name == "SDRBridge" and (not source_id or not profile_id or self.port.value() < 1024):
                raise ValueError("Source et profil requis. Port UDP entre 1024 et 65535.")
            bridge["subscription"] = dict(host=self.server.text(), port=self.api_port.value(),
                                          source_id=source_id, profile_id=profile_id,
                                          profile_revision=self.revision.value())
        same = (self.saved_soapy.get("device","")==self.device.currentText()
                and self.saved_soapy.get("channel",0)==self.channel.value())
        old = self.saved_soapy.get("settings",{}) if same else {}
        direct = {k:v for k,v in old.items() if k in ("gains","options","channel_options","ppm")}
        direct.setdefault("options",{})
        direct["fs"] = fs
        for key, field in self.options.items():
            value = field.text().strip()
            if value:
                direct[key] = value if key in ("antenna", "clock") else float(value)
        if self.agc.currentIndex():
            direct["agc"] = self.agc.currentIndex() == 2
        if name == "SoapySDR" and (direct.get("center", 1) <= 0 or direct.get("bandwidth", 1) <= 0):
            raise ValueError("Le centre et la bande doivent être positifs")
        if name == "SoapySDR" and direct.get("agc") and ("gain" in direct or direct.get("gains")):
            raise ValueError("Supprimer le gain manuel pour activer l’AGC")
        soapy = dict(device=self.device.currentText(), channel=self.channel.value(), settings=direct)
        target = {}
        label = self.target.text().strip()
        if self.hz.text().strip():
            hz = float(self.hz.text())
            if not label:
                raise ValueError("Nommer la cible ou laisser la fréquence libre")
            if self.original.get("hz") and label == self.original.get("name"):
                entry = CatalogueEntry(**self.original)
                if hz != entry.hz:
                    entry = entry.override(hz, at=time())
            else:
                entry = CatalogueEntry(label, hz, "manual", overrides=self.original or None)
            target = entry.record()
        elif label:
            target = {"name": label, "hz": None}
        uncertainty = float(self.utc_error.text()) if self.utc_error.text().strip() else None
        if uncertainty is not None and not 0 <= uncertainty < 86400:
            raise ValueError("Incertitude UTC hors domaine")
        period = self._period()
        if self.cadence.text().strip() and period is None:
            raise ValueError("La période Antrack doit être positive, ou vide si inconnue")
        lo_error = float(self.lo_error.text().replace(",", "."))
        if not isfinite(lo_error) or lo_error < 0:
            raise ValueError("Erreur OL totale positive ou nulle requise")
        antrack = dict(enabled=self.enable.isChecked(), host=self.address.text(), port=self.tcp.value(),
                       utc_error_s=uncertainty, cadence_s=period)
        result = dict(name=name, fs=fs, target=target, bridge=bridge, soapy=soapy,
                      reference_events=self.events, antrack=antrack, lo_error_hz=lo_error)
        json.dumps(result, allow_nan=False)
        return result



def _position(data):
    components = [f"{_readable(data.get('az_deg'))}° / {_readable(data.get('el_deg'))}°"]
    if data.get("sample_at"):
        components.append(data["sample_at"])
    if data.get("reason"):
        components.append(str(data["reason"]))
    return " · ".join(components)


def telemetry_text(f):
    """Résumé lisible de la publication conservée à un indice de A."""
    msg = f.meta.get("antrack")
    if not msg:
        return "Aucune publication. Activer la collecte dans les réglages de la source."
    t = msg["target"]
    doppler = t["doppler"]
    event, occ = t.get("next_event") or {}, t.get("occultation") or {}
    event = event if isinstance(event, dict) else {}
    occ = occ if isinstance(occ, dict) else {}
    visibility = "inconnue" if t.get("visible") is None else "oui" if t["visible"] else "non"
    stamp = doppler.get("sample_utc")
    clock = f.meta.get("time", {})
    return "\n".join([
        f"IQ {f.first} · {clock.get('time_domain', 'relative')} · "
        f"publication {msg.get('sequence')} du {msg['published_at']}",
        f"{t.get('name') or '—'} · {t.get('object_type') or '—'} · {msg.get('tracking_state') or '—'}",
        f"Prévu Az/El    {_position(t)}",
        f"Consigne        {_position(msg['setpoint'])}",
        f"Retour             {_position(msg['antenna'])}",
        f"Erreur             {_position(msg['error'])}",
        f"Distance {_readable(t.get('distance_km'))} km · "
        f"vitesse radiale {_readable(doppler.get('radial_velocity_km_s'))} km/s",
        f"Facteur {_readable(doppler.get('factor'))} · {doppler.get('quality') or '—'} · {_readable(stamp)}",
        f"Visible {visibility} · occultation {occ.get('state') or occ.get('reason') or '—'} · "
        f"{event.get('kind') or 'AOS/LOS'} {_readable(event.get('at'))}"
    ])


class TrackingDialog(W.QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setWindowTitle("Suivi Antrack et marge RF · lecture seule")
        self.setAttribute(C.Qt.WA_DeleteOnClose)
        self.resize(690, 590)
        layout = W.QVBoxLayout(self)
        self.title = _label("")
        self.status = _label("")
        self.freeze = W.QCheckBox("Geler les valeurs")
        layout.addLayout(_row(self.title, self.freeze))
        self.details = W.QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(155)
        layout.addWidget(self.details)
        self.bind_target = _button("Associer la cible publiée…", self.associate_target)
        self.on = _button("Activer la correction continue", lambda: self.change(True))
        self.off = _button("Arrêter la correction", lambda: self.change(False))
        layout.addLayout(_row(self.bind_target, self.on, self.off))
        layout.addWidget(self.status)
        layout.addWidget(_label("Seule B attend le point suivant. Au changement de cible ou à "
                                "l’expiration, un nouveau cumul démarre dès le retour d’une série valide."))
        plan = W.QGroupBox("Accord conseillé · conserver l’OL tant que la bande convient")
        form = W.QFormLayout(plan)
        self.horizon = _field(60, "Durée demandée en secondes")
        self.dc = _field(0, "Distance minimale entre le signal et le continu en Hz")
        self.error = _field(0, "Borne totale, au moins celle de la source en Hz")
        form.addRow("Durée (s)", _row(self.horizon, W.QLabel("Éviter DC (Hz)"), self.dc,
                                      W.QLabel("Erreur OL (Hz)"), self.error))
        self.forecast, self.budget = _label(""), _label("")
        form.addRow(self.forecast)
        form.addRow(self.budget)
        layout.addWidget(plan)
        layout.addWidget(_label("L’erreur OL saisie ici sert à la prévision. Pour la capture, la saisir "
                                "dans les réglages de la source. Interface réelle à qualifier."))
        layout.addWidget(_button("Fermer", self.close))
        self.message = ""
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(250)
        self.refresh()

    def associate_target(self):
        p = self.owner.pipe
        f = p.last
        if not p.live or f is None:
            return
        msg = f.meta.get("antrack") or {}
        name = msg.get("target", {}).get("name")
        if not name:
            return
        freq, ok = W.QInputDialog.getText(self, f"Associer {name}",
                                         "Fréquence nominale émise (Hz), aller simple")
        if ok:
            try:
                anchor = _clock_anchor(f)
                start = anchor + f.t0 if anchor is not None else None
                entry = CatalogueEntry(name, float(freq.replace(",", ".")), "manual",
                                       start_utc_s=start, overrides=f.meta.get("target"))
                if self.owner.pipe is not p:
                    raise ValueError("La source a changé")
                self.owner.source_settings["target"] = entry.record()
                p.annotate(f.first, "target_selected", target=entry.record())
                self.message = ""
            except (TypeError, ValueError) as exc:
                self.message = str(exc)
            self.refresh()

    def change(self, enabled):
        f = self.owner.pipe.last
        try:
            law = Law()
            if enabled:
                state = (f.meta.get("quality") or {}).get("pointing") or {}
                entry = f.meta.get("target") or {}
                q = self.owner.rf.a(entry["hz"] * state["factor"]) if state.get("factor") else 0.
                law = Law(q=q, source=CONTINUOUS, target=entry.get("name"))
            self.owner.configure(replace(self.owner.cfg, law=law))
            self.message = ""
        except (ValueError, KeyError, TypeError) as exc:
            self.message = str(exc)
        self.refresh()

    def refresh(self):
        p, cfg = self.owner.pipe, self.owner.cfg
        f = p.last if p else None
        self.on.setEnabled(bool(f and cfg.law.source != CONTINUOUS))
        self.off.setEnabled(bool(f and cfg.law != Law()))
        self.bind_target.setEnabled(bool(f and p.live and (f.meta.get("antrack") or {}).get("target")))
        if f is None:
            self.title.setText("En attente des IQ")
            return
        self.title.setText(pointing_summary(f))
        if not self.freeze.isChecked():
            self.details.setPlainText(telemetry_text(f))
        active = "Suivi continu" if cfg.law.source == CONTINUOUS else "Suivi continu désactivé"
        self.status.setText(self.message or (active + " · " + (p.reason or "B disponible")))
        law = p.current_law if cfg.law.source == CONTINUOUS else cfg.law
        try:
            h, error, dc = (float(field.text().replace(",", "."))
                            for field in (self.horizon, self.error, self.dc))
            params = f, self.owner.rf, cfg, h, error, dc, law
            v = tuning(*params)
            self.forecast.setText(prediction(*params))
            advice, bins = v["advice_hz"], v["time_bins"]
            center = "indisponible" if advice is None else f"{advice:.3f} Hz"
            temporal = "inconnue" if bins is None else f"{bins:.4g} bin(s) naturels"
            origin = "limite d’échantillonnage" if not f.meta.get("bandwidth_hz") else "bande publiée"
            guard = "décalage DC retenu" if v["dc_shift"] else "centrage de l’enveloppe"
            self.budget.setText(
                f"Accord initial {center} · {guard}\n"
                f"{v['useful_hz']:.1f} Hz ({origin}) · demi-bande réservée {v['transition_hz']:.1f} Hz\n"
                f"Erreur cumulée connue ≤ {v['error_hz']:.4g} Hz · part temporelle {temporal}")
        except (ValueError, TypeError) as exc:
            self.forecast.setText("Marge indisponible")
            self.budget.setText(str(exc))


def tracking_dialog(owner):
    dialog = TrackingDialog(owner)
    dialog.show()
    return dialog
