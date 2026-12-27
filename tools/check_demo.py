"""Parcours de démonstration Windows dans un profil temporaire distinct."""
import tempfile
from pathlib import Path
import numpy as np
from PyQt5 import QtCore as C, QtWidgets as W
from deepspace.gui import Observatory


def main():
    root=Path(__file__).resolve().parents[1]
    W.QApplication.setAttribute(C.Qt.AA_EnableHighDpiScaling)
    app=W.QApplication.instance() or W.QApplication([])
    app.setStyle("Fusion")
    with tempfile.TemporaryDirectory(dir=root) as work:
        window=Observatory(work)
        window.show()
        action=next(a for a in window.findChildren(W.QAction) if a.text()=="Simulation")
        action.trigger()
        readings=[]
        def sample():
            try:
                view=window.scope["B"]
                view.flush()
                if view.last is not None:
                    peak=float(view.last.hz[np.argmax(view.last.psd)])
                    saved=window.grab().save(str(root/"proof"/"demo.png"))
                    readings.append((peak,saved))
            finally:
                window.close()
        C.QTimer.singleShot(2800,sample)
        app.exec_()
        assert readings==[(0.,True)],readings
        print("Simulation · bouton de réinitialisation · maximum B 0 Hz")


if __name__=="__main__":
    main()
