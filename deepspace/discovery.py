"""Inventaire Soapy partagé par les deux écrans de sélection, sans ouverture."""
import os
from queue import Empty, SimpleQueue
import sys
from threading import Thread

from PyQt5 import QtCore as C, QtWidgets as W

from . import adapters


def interactive():
    return (W.QApplication.platformName() not in ("offscreen", "minimal")
            and "PYTEST_CURRENT_TEST" not in os.environ
            and not any(arg.split("=")[0] in ("--capture-ecran", "--quitter-ms") for arg in sys.argv))


def live(owner):
    # L'entrée Bridge et l'entrée Soapy partagent le verrou de réception.
    pipe = getattr(owner, "pipe", None)
    return bool(getattr(pipe, "live", False) and not pipe.done.is_set())


def _enumerate(out):
    # Le thread ne conserve aucun widget, même si la fenêtre ou Qt disparaît.
    try:
        selectors = {}
        for item in adapters.soapy_devices():
            if item:
                audio = item.get("driver", "").lower() == "audio"
                text = ",".join(f"{key}={value}" for key, value in item.items())
                selectors.setdefault(tuple(sorted(item.items())), (audio, text))
        # Un pilote audio peut annoncer plusieurs interfaces même en l'absence de SDR.
        devices = sorted(selectors.values(), key=lambda entry: entry[0])
        out.put((tuple(text for _, text in devices), sum(audio for audio, _ in devices), ""))
    except Exception as exc:
        out.put((None, 0, str(exc) or type(exc).__name__))


class Inventory(C.QObject):
    changed = C.pyqtSignal()

    def __init__(self, app):
        super().__init__(app)
        self.devices = None
        self.audio_count = 0
        self.error = ""
        self.running = self.closed = False
        self.results = SimpleQueue()
        self.timer = C.QTimer(self, interval=50)
        self.timer.timeout.connect(self._receive)
        app.aboutToQuit.connect(self.stop)

    def stop(self):
        self.closed = True
        self.running = False
        self.timer.stop()

    def request(self, refresh=False):
        if self.closed or not interactive():
            return
        if self.running:
            self._receive()  # La liste peut être prête avant le premier tick Qt.
            return
        if not refresh and (self.devices is not None or self.error):
            return
        self.running = True
        self.changed.emit()
        Thread(target=_enumerate, args=(self.results,), name="Soapy-inventory", daemon=True).start()
        self.timer.start()

    def _receive(self):
        if self.closed:
            return
        try:
            devices, audio_count, self.error = self.results.get_nowait()
        except Empty:
            return
        self.timer.stop()
        self.running = False
        if devices is not None:
            self.devices = devices
            self.audio_count = audio_count
        self.changed.emit()

    def populate(self, combo, *, keep_empty=False):
        """Conserver un sélecteur manuel ou mémorisé, même absent de la liste."""
        if self.devices is None or self.devices == tuple(combo.itemText(i) for i in range(combo.count())):
            return
        text = combo.currentText()
        pos = combo.lineEdit().cursorPosition()
        with C.QSignalBlocker(combo):
            combo.clear()
            combo.addItems(self.devices)
            if text or keep_empty:
                combo.setCurrentIndex(combo.findText(text))
                combo.setEditText(text)
                combo.lineEdit().setCursorPosition(pos)

    def message(self):
        if self.running:
            return "Recherche des récepteurs SoapySDR en cours…"
        if self.error:
            previous = " · liste précédente conservée" if self.devices else ""
            return f"Détection indisponible · {self.error}{previous}"
        if self.devices is None:
            return "Aucune détection automatique dans ce mode."
        if not self.devices:
            return "Aucun SDR détecté. Vérifier la connexion ou libérer le récepteur, puis actualiser."
        radios = len(self.devices) - self.audio_count
        if not radios:
            return "Entrées audio uniquement · aucun SDR détecté. Vérifier le pilote puis actualiser."
        audio = f" + {self.audio_count} audio" if self.audio_count else ""
        return f"{radios} SDR{audio} · choisir le canal puis Capacités."


def inventory():
    app = W.QApplication.instance()
    if not hasattr(app, "_soapy_inventory"):
        app._soapy_inventory = Inventory(app)
    return app._soapy_inventory


def prewarm():
    inventory().request()
