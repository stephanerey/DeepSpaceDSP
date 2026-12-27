"""Regression for the white Qt tab page, using actual rendered Fusion pixels."""
import os
from pathlib import Path

import numpy as np
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W
import pytest

from deepspace.appearance import DisplayEditor
from deepspace.gui import STYLE
from deepspace.sources_ui import SourceDialog
from deepspace.views import Scope


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    if os.name == "nt":
        monkeypatch.setenv("QT_QPA_FONTDIR", str(Path(os.environ["SystemRoot"])/"Fonts"))
    app = W.QApplication.instance() or W.QApplication([])
    app.setStyle("Fusion")
    app.setFont(G.QFont("Segoe UI", 9))
    owner = W.QMainWindow()
    owner.home = tmp_path
    owner.setStyleSheet(STYLE)
    yield app, owner
    owner.close()
    owner.deleteLater()
    app.processEvents()


def luminance(image):
    image = image.convertToFormat(G.QImage.Format_RGB888)
    data = np.frombuffer(image.bits().asstring(image.sizeInBytes()), dtype=np.uint8)
    rgb = data.reshape(image.height(), image.bytesPerLine())[:, :3*image.width()].reshape(-1, 3)/255.
    linear = np.where(rgb <= .04045, rgb/12.92, ((rgb+.055)/1.055)**2.4)
    return linear @ [.2126, .7152, .0722]


def pixels(dialog, widget, rect=None):
    """Sample the composited backing surface, including transparent labels."""
    assert widget.isVisibleTo(dialog)
    image = dialog.grab().toImage()
    rect = rect if rect is not None else widget.rect()
    p = widget.mapTo(dialog, rect.topLeft())
    ratio = image.devicePixelRatio()
    return luminance(image.copy(*(round(v*ratio) for v in (p.x(), p.y(), rect.width(), rect.height()))))


def readable(dialog, widget, rect=None):
    sample = pixels(dialog, widget, rect)
    background = np.median(sample)
    assert background < .08
    # More than one isolated bright pixel must reach the requested contrast.
    assert np.count_nonzero((sample+.05)/(background+.05) >= 4.5) >= 5


def label(dialog, text):
    return next(w for w in dialog.findChildren(W.QLabel) if w.isVisibleTo(dialog) and text in w.text())


@pytest.mark.parametrize("channel", ["A", "B"])
def test_tabbed_editor_and_disabled_fields(desktop, channel):
    app, owner = desktop
    scope = Scope(channel, owner)
    original = scope.settings()
    dlg = DisplayEditor(scope, scope.profile, (np.arange(5.), np.arange(4.)))
    tabs = dlg.findChild(W.QTabWidget)
    dlg.show()
    app.processEvents()
    readable(dlg, label(dlg, "Couleur"))
    readable(dlg, label(dlg, "Décroissance"))
    readable(dlg, tabs.tabBar(), tabs.tabBar().tabRect(0))
    readable(dlg, tabs.tabBar(), tabs.tabBar().tabRect(1))
    baseline = dlg.readers["base"].__self__
    assert not baseline.isEnabled()
    readable(dlg, baseline.lineEdit())
    auto = dlg.readers["auto_scale"].__self__
    assert auto.isChecked()
    check = pixels(dlg, auto, C.QRect(0, 0, 17, auto.height()))
    auto.click()
    app.processEvents()
    assert baseline.isEnabled()
    assert np.count_nonzero(check > .35) > np.count_nonzero(
        pixels(dlg, auto, C.QRect(0, 0, 17, auto.height())) > .35)
    readable(dlg, baseline.lineEdit())
    tabs.setCurrentIndex(1)
    app.processEvents()
    readable(dlg, label(dlg, "Durée par ligne"))
    readable(dlg, label(dlg, "Contraste"))
    for key in ("floor", "ceiling"):
        field = dlg.readers[key].__self__
        assert not field.isEnabled()
        readable(dlg, field.lineEdit())
    dlg.reject()
    assert scope.settings() == original


def test_nested_receiver_pages_readable_without_connecting(desktop):
    app, owner = desktop
    dlg = SourceDialog(owner, {})
    dlg.show()
    app.processEvents()
    readable(dlg, label(dlg, "Adresse locale"))
    readable(dlg, label(dlg, "Serveur TCP"))
    assert not dlg.api_port.isEnabled()
    readable(dlg, dlg.api_port.lineEdit())
    dlg.subscribe.click()
    app.processEvents()
    assert dlg.api_port.isEnabled()
    readable(dlg, dlg.api_port.lineEdit())
    dlg.name.setCurrentText("SoapySDR")
    app.processEvents()
    readable(dlg, label(dlg, "Gain (dB)"))
    # Placeholder of an empty native edit, excluding its focus frame.
    w = dlg.options["gain"]
    readable(dlg, w, w.rect().adjusted(3, 3, -3, -3))
    tabs = dlg.findChild(W.QTabWidget)
    for i, key in ((1, "Incertitude UTC"), (2, "Fréquence (Hz)")):
        tabs.setCurrentIndex(i)
        app.processEvents()
        readable(dlg, label(dlg, key))
    assert dlg.listener.state() == dlg.listener.UnconnectedState
    dlg.reject()


def test_numeric_arrows_and_standard_dialogs(desktop):
    app, owner = desktop
    dlg = W.QInputDialog(owner)
    dlg.setInputMode(W.QInputDialog.IntInput)
    dlg.setIntValue(27)
    dlg.setLabelText("Fenêtre de contrôle")
    dlg.show()
    app.processEvents()
    readable(dlg, label(dlg, "Fenêtre"))
    spin = dlg.findChild(W.QSpinBox)
    for y in (0, spin.height()//2):
        readable(dlg, spin, C.QRect(spin.width()-20, y, 18, spin.height()//2))
    dlg.reject()
    message = W.QMessageBox(W.QMessageBox.Warning, "Essai", "Contrôle de contraste",
                            W.QMessageBox.Ok, owner)
    # Windows offscreen aborts inside QMessageBox.show even with the default
    # Fusion style. Render its real children without entering the native loop.
    message.ensurePolished()
    message.resize(365, 102)
    message.layout().activate()
    readable(message, label(message, "Contrôle"))


def test_production_modals_no_pale_surface(desktop, tmp_path):
    from tools.check_modals import capture
    capture(tmp_path, extra=True)
    for key in ("spectre", "waterfall", "sources", "soapy", "antrack", "cible", "loi_fft"):
        image = G.QImage(str(tmp_path / ("modal_" + key + ".png")))
        assert not image.isNull()
        assert np.mean(luminance(image) < .1) > .85, key
