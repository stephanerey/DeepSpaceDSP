"""Contrôle ciblé des graphiques DSN sur la plate-forme Qt locale."""
from pathlib import Path
from dataclasses import replace
from tempfile import TemporaryDirectory
import numpy as np
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
if os.name=="nt":
    os.environ.setdefault("QT_QPA_FONTDIR",os.path.join(os.environ["SystemRoot"],"Fonts"))
from PyQt5 import QtGui as G, QtWidgets as W
from deepspace.gui import Observatory
from deepspace import research_ui
from deepspace.candidate import examine
from deepspace.model import RF
from deepspace.timeline import simulation
from deepspace.storage import Reader,Writer


def check():
    app=W.QApplication.instance() or W.QApplication([])
    app.setStyle("Fusion")
    app.setFont(G.QFont("Segoe UI",9))
    with TemporaryDirectory() as folder:
        root=Path(folder)
        win=Observatory(root)
        try:
            frame=next(simulation(seconds=20,block=400000))
            frame=replace(frame,meta={**frame.meta,"target":{"name":"ON"}})
            off=next(simulation(seconds=10,block=200000,seed=20261227,amplitude=0,session="témoin"))
            off=replace(off,meta={**off.meta,"target":{"name":"OFF"}})
            rf=RF(frame.center,((8300e6,1),))
            config,measure,arrays=examine(frame,win.cfg,rf,np.arange(-5,6)*.1,100,off=off,off_rf=rf)
            assert measure["off"] is not None and measure["global_p"] is None
            folder=win.sessions/"profil"
            with Writer(folder,{"provenance":"simulation"}) as writer:
                writer.write(frame)
            Reader(folder).save_analysis(config,measure,arrays)
            for title,dialog in [("carte",research_ui.present(win,Reader(folder))),
                                 ("temoins",research_ui.reference_window(win))]:
                app.processEvents()
                assert dialog.isVisible()
                assert dialog.grab().save("proof/"+title+".png")
                if title=="carte":
                    tabs=dialog.findChild(W.QTabWidget)
                    for idx in range(tabs.count()):
                        if tabs.tabText(idx) in ("Témoins","ON − OFF","Trajectoire"):
                            tabs.setCurrentIndex(idx)
                            app.processEvents()
                            key={"Témoins":"off","ON − OFF":"difference","Trajectoire":"suivi"}[tabs.tabText(idx)]
                            assert dialog.grab().save("proof/"+key+".png")
                dialog.close()
        finally:
            win.close()
        app.processEvents()


if __name__=="__main__":
    check()
