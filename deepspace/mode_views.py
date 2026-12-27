"""Compact, detachable result views. Plot only the requested page."""
import json
import numpy as np
from PyQt5 import QtCore as C, QtWidgets as W
import pyqtgraph as pg

from .astro_ui import lines, image_plot
from .mode_analysis import DSN, FLUX, HI, ECHO, PULSAR, adjust_plateaux
from .research_ui import db


def num(x, precision=3):
    if x is None or not np.isfinite(x):
        return "—"
    text = f"{x:,.{precision}f}"
    if precision:
        text = text.rstrip("0").rstrip(".")
    return text.replace(","," ").replace(".",",")


def hint(text=""):
    w = W.QLabel(text)
    w.setTextFormat(C.Qt.PlainText)
    w.setWordWrap(True)
    w.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Preferred)
    return w


def summary(result):
    mode,r = result.mode,result.report
    if mode==DSN:
        check = r.get("confirmation")
        state = (f"Contrôle disjoint · {check['windows']} FFT · "
                 f"{num(check['psd_at_fixed_hz'],9)} FS/Hz") if check else "Sans contrôle disjoint"
        return (f"Résidu {num(r['residual_hz'],5)} Hz · pente {num(r['drift_hz_s'],6)} Hz/s · "
                f"{num(r['used_s'])} s utiles · score local {num(r['peak_score'])} · seuil global non qualifié\n"
                f"{state} · {r['control_status']}")
    if mode==FLUX:
        uncertainty = r.get("uncertainty")
        error = "—" if uncertainty is None else num(100*uncertainty,4)
        return (f"Y {num(r['y'],6)} · excès {num(100*r['excess'],4)} ± {error} % · "
                + ("gain fixe vérifié" if r.get("gain_verified") else "gain non qualifié"))
    if mode==HI:
        return (f"Radio topocentrique · {num(r['velocity_kms'],4)} km/s · "
                f"largeur {num(r['width_hz'])} Hz · intégrale {num(r['integral'],6)} Hz")
    if mode==ECHO:
        if "rows" in r:
            return f"{r['utc']} · S/B {num(r['snr_db'])} dB · journal seul, sans IQ ni retard"
        if "echo10" in r:
            return "Simulations de 10 et 40 Hz · même puissance intégrée · aucun retard déduit"
        return (f"Largeur {num(r['width_hz'])} Hz · intégrale {num(r['integral'],9)} FS · "
                "retard indisponible")
    if mode==PULSAR:
        return (f"{r['qualification']} · {r['turns_observed']} tours · "
                f"retard {num(r['max_delay_ms'],4)} ms")
    return (f"Pic dans A {num(r['peak_a_hz'])} Hz · puissance {num(r['power_fs'],9)} FS · "
            f"fond {num(r['background_fs_hz'],12)} FS/Hz")


def _pages(result):
    a,r,mode = result.arrays,result.report,result.mode
    pages = {}
    def curve(name,xlabel,ylabel,x,pairs):
        pages[name] = lambda: lines("",xlabel,ylabel,x,*pairs)
    def image(name,xlabel,ylabel,x,y,z):
        pages[name] = lambda: image_plot("",xlabel,ylabel,x,y,z)
    if mode==DSN:
        image("Recherche","Résidu (Hz)","Dérive (Hz/s)",a["grid_hz"],a["slopes"],a["score"])
        labels = (("corrected","Loi testée"),("fixed","Fixe"),("wrong","Pente témoin"),("off","OFF"))
        curve("Témoins","Résidu (Hz)","dBFS/Hz",a["hz"],[(label,db(a[k])) for k,label in labels if k in a])
        if "on_minus_off" in a:
            curve("ON – OFF","Résidu (Hz)","FS/Hz",a["hz"],[("Excès",a["on_minus_off"])])
        curve("Effet de la loi","Résidu (Hz)","FS/Hz",a["hz"],[("Corrigé − fixe",a["difference"])])
        curve("Zéro B","Temps (s)","dBFS/Hz",a["time_s"],
              [("Zéro",db(a["zero_psd"])),("Bruit",db(a["noise_psd"]))])
        curve("Doppler","Temps (s)","Hz dans A",a["time_s"],
              [("Pic observé",a["raw_hz"]),("Prédiction",a["prediction_hz"])])
        curve("Cumul","Temps (s)","FS/Hz",a["convergence_s"],[("Zéro B",a["convergence"])])
    elif mode==FLUX:
        curve("Plateaux","Temps (s)","Puissance relative",a["time_s"],
              [("A",np.where(a["valid"],a["power"],np.nan))])
        curve("Stabilité","Durée (s)","Variance",a["tau_s"],[("Allan",a["allan"])])
    elif mode==HI:
        x = (a["hz"]-r["rest_hz"])/1000
        traces = [("Excès",100*a["net"])]
        if "ideal" in a:
            traces.append(("Injection idéale",100*a["ideal"]))
        curve("Raie corrigée","Écart à la fréquence de repos (kHz)","Excès (%)",x,traces)
        curve("Bande","Écart (kHz)","Puissance relative",x,
              [(key.upper(),np.where(a["mask"],np.nan,a[key])) for key in ("on","off")])
        curve("Vitesse","Vitesse radio (km/s)","Excès (%)",a["velocity"],traces)
    elif mode==ECHO:
        if "cycle" in a:
            curve("Cycles","Cycle","S/B (dB)",a["cycle"],[("S/B journal",a["snr_db"])])
            curve("Fréquence","Cycle","Décalage (Hz)",a["cycle"],[("Écart audio",a["offset_hz"])])
        elif "echo10" in a:
            curve("Échos","Écart (Hz)","Densité relative",a["echo_hz"],
                  [("10 Hz",a["echo10_noisy"]),("40 Hz",a["echo40_noisy"])])
        else:
            curve("Profil","Fréquence dans A (Hz)","FS/Hz",a["hz"],[("Mesure",a["power"]),("Net",a["net"])])
    elif mode==PULSAR:
        p = a["phase"]
        curve("Repliement","Phase (tour)","Puissance relative",p,
              [("Corrigé",a["profile"]),("Brut",a["raw_profile"]),("Témoin",a["wrong_profile"])])
        for page,key in (("Sous-bandes","subbands"),("Deux moitiés","halves")):
            curve(page,"Phase (tour)","Puissance relative",p,[("1",a[key][0]),("2",a[key][1])])
        image("Phase / temps","Phase (tour)","Temps (s)",p,a["time_s"],a["phase_time"])
        image("Phase / fréquence","Phase (tour)","Canal (MHz)",p,a["frequency_mhz"],a["phase_frequency"])
        image("Période témoin","Phase (tour)","Temps (s)",p,a["time_s"],a["wrong_time"])
        curve("Couverture","Temps (s)","Poids",a["time_s"],[("Couverture",a["time_coverage"])])
        curve("Masques","Fréquence (MHz)","Exclu",a["frequency_mhz"],[("Canal",a["channel_mask"].astype(float))])
        curve("Dispersion","Fréquence (MHz)","Retard (ms)",a["frequency_mhz"],[("Retard",a["delay_ms"])])
    else:
        curve("Bande mesurée","Écart dans A (Hz)","dBFS/Hz",a["hz"],[("Spectre A",db(a["power"]))])
    return pages


def fact_sheet(result):
    s,r = result.settings,result.report
    lines = [result.mode.upper(),result.origin,"",summary(result)]
    if s.get("simulation"):
        lines += ["","Simulation autonome · "+s["reference"]]
    else:
        target = s.get("target",{})
        lines += ["",f"Cible · {target.get('name') or 'non renseignée'}"]
        if "hz" in target:
            lines += [f"Nominale · {num(target['hz'],6)} Hz · {target.get('source') or 'origine inconnue'}"]
    if "input" in s:
        info = s["input"]
        lines += ["",f"Session · {info['session_id']} · {info['source_id']}",
                  f"Époque {info['epoch']} · segment {info['segment_id']}",
                  f"IQ A · [{info['first']}, {info['end_exclusive']}[ · {num(info['rate_hz'])} éch/s",
                  f"Centre SDR · {num(info['center_hz'],6)} Hz · gain {num(info['gain_db'])} dB",
                  "Empreinte SHA-256 · "+info["iq_sha256"]]
    if result.mode==DSN:
        grid = s["processing"]["b"]
        lines += ["",f"Recherche sur {r['grid_trials']} cases · {len(s['slopes'])} pentes",
                  f"{r['windows']} FFT · {grid['window']} · N = K = {grid['n']} · ENBW {num(r['enbw_hz'],6)} Hz",
                  f"t {num(r['epoch_s'],6)} s · A {num(r['f_A_hz'],6)} Hz · RF {num(r['sky_hz'],6)} Hz",
                  f"Loi · {s['processing']['law']['source']}",s["selection_policy"]]
        check = r.get("confirmation")
        if check:
            bounds = check["used"]
            lines += ["",f"Contrôle · [{bounds['source_start']}, {bounds['source_end_exclusive']}[",
                      f"Couple imposé · {num(check['fixed_residual_hz'],6)} Hz et {num(check['fixed_drift_hz_s'],6)} Hz/s",
                      check["classification"]]
        lines += ["",r["qualification"],r["uncertainty"]]
    if "path" in s:
        lines += ["","Fichier · "+s["path"]]
    return "\n".join(lines)


class ResultView(W.QWidget):
    def __init__(self,result,export,detach=None,update=None):
        super().__init__()
        self.result = result
        self.changed = update
        self.setObjectName("modeResult")
        self.setMinimumSize(0,0)
        self.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Ignored)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(5,3,5,4)
        layout.setSpacing(3)
        options = W.QHBoxLayout()
        self.pages = _pages(result)
        self.choice = W.QComboBox(objectName="modeResultPage")
        self.choice.addItems(list(self.pages)+["Fiche et provenance","Données JSON"])
        self.choice.setMinimumContentsLength(8)
        self.choice.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        options.addWidget(self.choice,1)
        if result.continuum is not None and update:
            self.apply = W.QPushButton("Mesurer les zones",objectName="applyPlateaux")
            self.apply.clicked.connect(self.measure)
            options.addWidget(self.apply)
        if detach:
            button = W.QPushButton("Détacher",objectName="detachModeResult")
            button.clicked.connect(lambda:detach(self.result))
            options.addWidget(button)
        else:
            save = W.QPushButton("Exporter…",objectName="exportModeResult")
            save.clicked.connect(lambda:export(self.result))
            options.addWidget(save)
        layout.addLayout(options)
        self.source = hint(result.origin)
        self.source.setObjectName("modeResultOrigin")
        self.source.setStyleSheet("color:#6ee6be; font-weight:600")
        layout.addWidget(self.source)
        self.content = W.QVBoxLayout()
        layout.addLayout(self.content,1)
        self.info = hint(summary(result))
        self.info.setObjectName("modeResultSummary")
        layout.addWidget(self.info)
        self.choice.currentTextChanged.connect(self.draw)
        self.draw(self.choice.currentText())

    def draw(self,page):
        while self.content.count():
            self.content.takeAt(0).widget().deleteLater()
        self.zones = []
        if hasattr(self,"apply"):
            self.apply.setVisible(page=="Plateaux")
        if page in self.pages:
            w = self.pages[page]()
            if page=="Témoins":
                span = self.result.settings["span_hz"]
                w.setXRange(-span,span,padding=0)
                w.getPlotItem().legend.setOffset((10,-10))
            if page=="Recherche":
                report = self.result.report
                w.plot([report["residual_hz"]],[report["drift_hz_s"]],symbol="o",
                       symbolBrush=None,symbolPen="w",symbolSize=16)
            if page=="Plateaux":
                r = self.result
                for j,pair in enumerate(r.settings.get("zones",())):
                    brush = (51,216,179,42) if j!=1 else (255,195,91,40)
                    zone = pg.LinearRegionItem(pair,brush=brush,movable=self.changed is not None)
                    w.addItem(zone)
                    self.zones.append(zone)
            if page=="Bande mesurée":
                center,width = self.result.settings["center"],self.result.settings["width"]
                w.addItem(pg.LinearRegionItem([center-width,center+width],movable=False,
                                              brush=(51,216,179,40)))
        else:
            w = W.QPlainTextEdit()
            w.setReadOnly(True)
            if page=="Fiche et provenance":
                w.setPlainText(fact_sheet(self.result))
            else:
                w.setPlainText(json.dumps(dict(origin=self.result.origin,settings=self.result.settings,
                                              result=self.result.report),ensure_ascii=False,indent=2,
                                          default=lambda v:v.tolist()))
        w.setMinimumSize(0,0)
        self.content.addWidget(w,1)

    def measure(self):
        try:
            self.result = adjust_plateaux(self.result,[list(zone.getRegion()) for zone in self.zones])
            self.changed(self.result)
            self.info.setText(summary(self.result))
        except ValueError as exc:
            self.info.setText(str(exc))
