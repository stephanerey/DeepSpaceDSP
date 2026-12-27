"""Captures des graphiques de simulation sur le moteur de rendu Qt Windows."""
from tempfile import TemporaryDirectory
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
if os.name=="nt":
    os.environ.setdefault("QT_QPA_FONTDIR",os.path.join(os.environ["SystemRoot"],"Fonts"))
from PyQt5 import QtGui as G, QtWidgets as W
from deepspace import astro_ui
from deepspace.gui import Observatory


def run():
    app=W.QApplication.instance() or W.QApplication([])
    app.setStyle("Fusion")
    app.setFont(G.QFont("Segoe UI",9))
    with TemporaryDirectory() as root:
        win=Observatory(root)
        try:
            for fn in (astro_ui.continuum,astro_ui.spectroscopy,astro_ui.pulsar):
                dlg=fn(win)
                app.processEvents()
                assert dlg.isVisible()
                assert dlg.grab().save(f"proof/{fn.__name__}.png")
                dlg.close()
        finally:
            win.close()
        app.processEvents()


if __name__=="__main__":
    run()
