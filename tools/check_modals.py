"""Capture the production Qt dialogs in isolation. No receiver or saved profiles."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ["SystemRoot"])/"Fonts"))

import numpy as np
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W

from deepspace.appearance import DisplayEditor
from deepspace.dialogs import processing
from deepspace.dsp import Config
from deepspace.gui import STYLE
from deepspace.sources_ui import SourceDialog
from deepspace.views import Scope


def capture(directory, extra=False):
    app = W.QApplication.instance() or W.QApplication([])
    app.setStyle("Fusion")
    app.setFont(G.QFont("Segoe UI", 9))
    directory = Path(directory)
    directory.mkdir(exist_ok=True, parents=True)

    def save(dialog, name):
        app.processEvents()
        if not dialog.grab().save(str(directory / ("modal_" + name + ".png"))):
            raise OSError("Échec de la capture " + name)

    with TemporaryDirectory() as home:
        window = W.QMainWindow()
        window.home = Path(home)
        window.setStyleSheet(STYLE)
        dock = W.QDockWidget("B", window)
        window.addDockWidget(C.Qt.RightDockWidgetArea, dock)
        scope = Scope("B")
        dock.setWidget(scope)

        rng = np.random.default_rng(20261227)
        y, x = np.histogram(rng.normal(-56., 6., 10000), bins=80)
        editor = DisplayEditor(scope, scope.profile, (x, y))
        editor.show()
        save(editor, "spectre")
        editor.findChild(W.QTabWidget).setCurrentIndex(1)
        save(editor, "waterfall")
        editor.reject()

        source = SourceDialog(window, {})
        source.show()
        save(source, "sources")
        if extra:
            source.name.setCurrentText("SoapySDR")
            save(source, "soapy")
            for i, label in ((1, "antrack"), (2, "cible")):
                source.findChild(W.QTabWidget).setCurrentIndex(i)
                save(source, label)
        source.reject()

        # Use the actual modal dialog and leave its configuration uncommitted.
        captured = []
        def inspect():
            dialog = app.activeModalWidget()
            if dialog is not None:
                try:
                    save(dialog, "loi_fft")
                    captured.append(dialog.windowTitle())
                finally:
                    dialog.reject()
        C.QTimer.singleShot(0, inspect)
        processing(window, Config(), None)
        if not captured:
            raise RuntimeError("Dialogue de traitement inaccessible")
        window.close()
        window.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    capture(Path(__file__).resolve().parents[1] / "proof")
