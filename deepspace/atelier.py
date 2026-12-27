"""Guide local et relecture pédagogique. Aucun accès RF ni réseau au lancement."""
from dataclasses import replace
from pathlib import Path

import numpy as np
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W

from .dsp import Config, Law
from .storage import Reader


def guide(parent):
    path = Path(__file__).resolve().parents[1]/"docs/work/GUIDE_TEST.md"
    dialog = W.QDialog(parent)
    dialog.setWindowTitle("Guide de test · DeepSpaceDSP")
    dialog.setAttribute(C.Qt.WA_DeleteOnClose)
    dialog.resize(780, min(740, parent.height()))
    layout = W.QVBoxLayout(dialog)
    browser = W.QTextBrowser()
    palette = browser.palette()
    palette.setColor(G.QPalette.Link, G.QColor("#55e3ee"))
    palette.setColor(G.QPalette.LinkVisited, G.QColor("#74e5b9"))
    browser.setPalette(palette)
    browser.document().setDocumentMargin(18)
    browser.setOpenLinks(False)
    def follow(url):
        if url.scheme() == "https":
            G.QDesktopServices.openUrl(url)
        elif url.isRelative() and url.path():
            file = (path.parent/url.path()).resolve()
            if (file.is_relative_to(path.parents[2]) and file.is_file()
                    and file.suffix in (".png", ".md", ".json")):
                G.QDesktopServices.openUrl(C.QUrl.fromLocalFile(str(file)))
    browser.anchorClicked.connect(follow)
    browser.setMarkdown(path.read_text(encoding="utf-8-sig"))
    browser.setStyleSheet("QTextBrowser { font-size: 15px; color: #e4eff7; }")
    layout.addWidget(browser)
    close = W.QDialogButtonBox(W.QDialogButtonBox.Close)
    close.button(W.QDialogButtonBox.Close).setText("Fermer")
    close.rejected.connect(dialog.close)
    layout.addWidget(close)
    dialog.show()


class Workshop:
    """Compare deux lois en repartant toujours du même premier IQ."""
    def __init__(self, window, path):
        self.w = window
        self.path = Reader(path).path
        window.addToolBarBreak()
        self.bar = window.bar()
        self.title = W.QLabel(objectName="title")
        self.bar.addWidget(self.title)
        self.follow = window.action(self.bar, "Suivre la table", self.replay)
        self.fixed = window.action(self.bar, "Accord fixe", lambda:self.replay(fixed=True))
        self.other = self.path.with_name(self.path.name+"-RHCP")
        if (self.other/"session.json").exists():
            window.action(self.bar, "Témoin RHCP", lambda:self.replay(control=True))
        window.action(self.bar,"Zoom B ±25 Hz",self.zoom)
        self.value = W.QLabel(objectName="info")
        self.bar.addWidget(self.value)
        self.current = None
        self.reset = False
        window.timer.timeout.connect(self.update)
        self.replay()

    def replay(self, fixed=False, control=False):
        w = self.w
        if w.pipe.recording or w.pipe.live:
            raise ValueError("Terminez d’abord la capture ou la réception.")
        path = self.other if control else self.path
        context = Reader(path).context
        data = context["atelier"]
        cfg = Config.load(context["processing"])
        if fixed:
            cfg = replace(cfg, law=Law(float(cfg.law.evaluate(0)[0])))
        w.loop.setChecked(False)
        w.cum.setChecked(True)
        w.speed.setCurrentText("×50")
        w.replay(path, cfg=cfg)
        w.scope["A"].restore(dict(trace="Moyenne", rf_axis=False, seconds=2.))
        w.scope["B"].restore(dict(trace="Instantané", rf_axis=False, db_div=2, auto_scale=False,
                                  base=-67. if data["simulated"] else -64.,
                                  fill=False, seconds=0.))
        origin = "Simulation" if data["simulated"] else "ATA 4g "+data["polarization"]
        self.title.setText("Voyager 1  ·  "+origin)
        self.value.setText("Première FFT en cours…")
        self.reset = True
        self.current = path
        w.notice.setText("Comparez le cumul B à 0 Hz avec et sans suivi. Chaque bouton relit les mêmes instants.")

    def zoom(self):
        view = self.w.scope["B"]
        view.flush()
        if view.last is not None:
            view.spectrum.setXRange(-25,25,padding=0)

    def update(self):
        w = self.w
        visible = w.reader is not None and w.reader.path == self.current and w.mode == "Relecture A"
        if not visible:
            self.bar.hide()
            return
        if self.bar.isHidden():
            self.bar.show()
        p = w.pipe
        row, psd = p.latest, p.cumulative
        if row is None or psd is None or psd.shape != row.hz.shape or not w.cum.isChecked():
            self.value.setText("En attente du cumul B")
            return
        if self.reset and w.scope["B"].history.last is not None:
            self.zoom()
            self.reset = False
        hz = row.hz
        bins = np.flatnonzero(abs(hz) <= 25)
        ref = psd[(abs(hz) >= 100) & (abs(hz) <= 500)]
        if not len(bins) or not len(ref) or ref.mean() <= 0:
            self.value.setText("Bande de comparaison indisponible")
            return
        peak = int(bins[np.argmax(psd[bins])])
        ratio = psd[np.argmin(abs(hz))]/ref.mean()
        law = "Table" if w.cfg.law.table else ("Fixe" if not w.cfg.law.slope else "Pente")
        self.value.setText(f"{law}   ·   maximum local {hz[peak]:+.3f} Hz   ·   puissance à 0 Hz / fond  ×{ratio:.2f}")
        self.value.setToolTip("Maximum du cumul dans ±25 Hz. Fond moyen entre 100 et 500 Hz des deux côtés. "
                              "Ce rapport descriptif ne donne pas une probabilité de détection.")
