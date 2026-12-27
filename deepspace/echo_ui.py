"""Consultation des cycles WSJT-X et profils IQ observés dans la voie A."""

from datetime import datetime
import json
from pathlib import Path

import numpy as np
from PyQt5 import QtCore as C, QtWidgets as W
import pyqtgraph as pg

from .astro_ui import CYAN, AMBER, GREEN, PINK, publish_selection
from .dialogs import controls
from .echoes import measure_cycle
from .research_ui import plot, Task


def _text(x, precision=4):
    return "—" if x is None else f"{x:.{precision}f}" if isinstance(x, float) else str(x)


def _line(value=""):
    return W.QLineEdit(str(value))


def _pair(first, second):
    line = W.QHBoxLayout()
    line.addWidget(first)
    line.addWidget(second)
    return line


def _number(widget):
    return float(widget.text().strip().replace(",", "."))


class CycleSetup(W.QDialog):
    def __init__(self, parent, frame, record, fft, center):
        super().__init__(parent)
        self.setWindowTitle("Associer des IQ à un cycle · mesure en fréquence A")
        self.resize(660, 540)
        form = W.QFormLayout(self)
        form.addRow(W.QLabel(f"{record['utc']}    ·    A [{frame.first}, {frame.end}[    ·    {frame.fs:g} éch/s"))
        form.addRow(W.QLabel("Association manuelle. Vérifier le cycle et la portion reçue de l’écho."))
        self.fft = W.QSpinBox()
        self.fft.setRange(16, 2_000_000)
        self.fft.setValue(min(fft.n, frame.count))
        form.addRow("Points par FFT rectangulaire", self.fft)
        self.center = _line(round(center, 6))
        form.addRow("Centre de mesure dans A (Hz)", self.center)
        width = min(max(100., record["predicted_spread_hz"]), (frame.fs/2-abs(center))*.55)
        self.signal, self.full = _line(round(width, 5)), _line(round(1.5*width, 5))
        form.addRow("Demi-bandes signal / avec témoins (Hz)", _pair(self.signal, self.full))
        self.path = W.QComboBox()
        for label, key in [("Observé sans modèle", "observed"), ("EME monostatique", "monostatic"),
                           ("EME bistatique", "bistatic"), ("Aller simple", "one_way")]:
            self.path.addItem(label, key)
        form.addRow("Trajet", self.path)
        self.site_a, self.site_b = _line(), _line()
        self.site_a.setPlaceholderText("Site ou site TX")
        self.site_b.setPlaceholderText("Site RX distinct")
        form.addRow("Sites du modèle", _pair(self.site_a, self.site_b))
        self.convention, self.predicted = _line(), _line()
        self.convention.setPlaceholderText("Convention, source, signe")
        self.predicted.setPlaceholderText("Prévision dans A en Hz")
        form.addRow("Doppler et prévision facultative", _pair(self.convention, self.predicted))
        self.disk = W.QCheckBox(f"Utiliser l’étalement du disque de {record['predicted_spread_hz']:g} Hz")
        form.addRow(self.disk)
        self.path.currentIndexChanged.connect(self._path)
        self._path()
        self.ref = W.QGroupBox("Référence d’émission externe · facultative")
        self.ref.setCheckable(True)
        self.ref.setChecked(False)
        sub = W.QFormLayout(self.ref)
        self.wave_id, self.wave, self.source = _line(), _line(), _line()
        self.wave_id.setPlaceholderText("Identifiant")
        self.wave.setPlaceholderText("Forme d’onde et durée connues")
        sub.addRow("Émission", _pair(self.wave_id, self.wave))
        self.tx, self.rx = _line(), _line()
        sub.addRow("Date TX (ISO 8601 UTC)", self.tx)
        sub.addRow("Date RX mesurée (ISO 8601 UTC)", self.rx)
        self.source.setPlaceholderText("Origine des repères")
        self.sigma = _line()
        self.sigma.setPlaceholderText("1 σ hors horloge IQ (s)")
        sub.addRow("Datation instrumentale", _pair(self.source, self.sigma))
        self.attest = W.QCheckBox("Je confirme la qualification des repères et l’alignement des horloges")
        sub.addRow(self.attest)
        form.addRow(self.ref)
        controls(self, form)

    def _path(self):
        path = self.path.currentData()
        for widget in (self.site_a, self.convention, self.predicted):
            widget.setEnabled(path != "observed")
        self.site_b.setEnabled(path in ("bistatic", "one_way"))
        self.disk.setEnabled(path in ("bistatic", "monostatic"))

    def settings(self):
        sites = [w.text().strip() for w in (self.site_a, self.site_b) if w.isEnabled()]
        reference = None
        if self.ref.isChecked():
            reference = dict(waveform_id=self.wave_id.text().strip(), waveform=self.wave.text().strip(),
                             tx_utc=self.tx.text().strip(), rx_utc=self.rx.text().strip(),
                             instrumental_sigma_s=_number(self.sigma) if self.sigma.text().strip() else None,
                             timing_source=self.source.text().strip(), qualified=self.attest.isChecked(),
                             clocks_aligned=self.attest.isChecked())
        return dict(fft_samples=self.fft.value(), center_hz=_number(self.center),
                    half_signal_hz=_number(self.signal), half_total_hz=_number(self.full),
                    path=self.path.currentData(), sites=sites,
                    convention=self.convention.text().strip() if sites else None,
                    predicted_hz=_number(self.predicted) if sites and self.predicted.text().strip() else None,
                    use_disk_spread=self.disk.isEnabled() and self.disk.isChecked(), tx_reference=reference)


class EchoJournal(W.QDialog):
    def __init__(self, main, records):
        super().__init__(main)
        self.main, self.records = main, records
        self.associated = {}
        self.profiles = {}
        self.setWindowTitle("DeepSpaceDSP   /   WSJT-X Echo")
        self.resize(1130, 765)
        main.windows.append(self)
        layout = W.QVBoxLayout(self)
        self.header = W.QLabel("WSJT-X    /    Échos par cycle", objectName="title")
        layout.addWidget(self.header)
        self.notice = W.QLabel()
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(C.Qt.PlainText)
        layout.addWidget(self.notice)
        self.table = W.QTableWidget(len(records), 13)
        self.table.setHorizontalHeaderLabels(["UTC", "Bruit dB", "Doppler Hz", "Disque Hz", "N", "Q",
                                             "DF Hz", "S/B dB", "± dB", "DT s", "TS Hz", "Message", "IQ A"])
        self.table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(W.QAbstractItemView.SingleSelection)
        self.table.setStyleSheet("""
            QTableWidget {gridline-color:#29465d; selection-background-color:#175676;}
            QHeaderView::section {background:#123049; border:0; color:#b6edfd; padding:4px;}
        """)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.horizontalHeader().setFixedHeight(29)
        self.table.setFixedHeight(33 + 26*min(5, len(records)))
        for i, record in enumerate(records):
            row = [record["utc"][11:19], *(record[key] for key in
                   ("level_db", "doppler_hz", "predicted_spread_hz", "cycles", "quality",
                    "offset_hz", "snr_db", "snr_sigma_db", "diagnostic_dt_s",
                    "tone_spacing_hz", "echo_message")), None]
            for j, value in enumerate(row):
                item = W.QTableWidgetItem(_text(value, 2))
                item.setTextAlignment(C.Qt.AlignCenter)
                self.table.setItem(i, j, item)
        self.table.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
        layout.addWidget(self.table)
        self.tabs = W.QTabWidget()
        self.tabs.setStyleSheet("QWidget#echoPage {background:#102236;}")
        layout.addWidget(self.tabs)
        self.plots = []
        self.cursor = []
        self.seconds = np.array([datetime.fromisoformat(r["utc"]).timestamp() for r in records])
        self.seconds -= self.seconds[0]
        self._history()
        self.profile = plot("Spectre associé de A et fond soustrait", "Fréquence A (Hz)", "FS/Hz")
        self.tabs.addTab(self.profile, "Spectre du cycle")
        self.evolution = W.QWidget()
        self.evolution.setObjectName("echoPage")
        W.QGridLayout(self.evolution)
        self.tabs.addTab(self.evolution, "Évolution sur les IQ")
        self.raw = W.QPlainTextEdit()
        self.raw.setReadOnly(True)
        self.tabs.addTab(self.raw, "Valeurs du cycle")
        self.status = W.QLabel()
        self.status.setTextFormat(C.Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.attach = W.QPushButton("Mesurer et archiver la sélection A pour ce cycle…")
        self.attach.clicked.connect(lambda: main.guard(self._attach))
        export = W.QPushButton("Exporter le journal et les associations…")
        export.clicked.connect(lambda: main.guard(self._save))
        layout.addLayout(_pair(self.attach, export))
        self.table.currentCellChanged.connect(self.select)
        self.table.selectRow(0)
        self.select(0)
        self._trends()

    def _history(self):
        page = W.QWidget()
        page.setObjectName("echoPage")
        grid = W.QGridLayout(page)
        self.tabs.addTab(page, "Historique WSJT-X")
        for i, (key, title, unit, color) in enumerate([
                ("level_db", "Bruit reçu", "dB relatifs", CYAN),
                ("snr_db", "S/B moyen sur 2 500 Hz", "dB", GREEN),
                ("audio_peak_hz", "Pic audio et référence compensée", "Hz", AMBER),
                ("predicted_spread_hz", "Étalement prédit sur le disque entier", "Hz", PINK)]):
            p = plot(title, "Temps depuis le premier cycle (s)", unit)
            grid.addWidget(p, i//2, i%2)
            v = np.array([r[key] for r in self.records], float)
            p.plot(self.seconds, v, pen=color, symbol="o", symbolSize=5, symbolBrush=color)
            if key == "snr_db":
                error = np.array([r["snr_sigma_db"] for r in self.records], float)
                p.addItem(pg.ErrorBarItem(x=self.seconds, y=v, top=error, bottom=error, pen=GREEN))
            if key == "audio_peak_hz":
                p.addLine(y=1500., pen=pg.mkPen(CYAN, style=C.Qt.DashLine))
            self.cursor.append(p.addLine(x=0., pen="#94afc8"))
            self.plots.append(p)

    def _trends(self):
        layout = self.evolution.layout()
        while layout.count():
            old = layout.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for i, (title, unit, keys) in enumerate([
                ("Fréquence dans A", "Hz", [("center_hz", "Mesure"), ("predicted_hz", "Modèle")]),
                ("Largeur à mi-hauteur et disque entier", "Hz",
                 [("width_hz", "Mi-hauteur"), ("predicted_spread_hz", "Disque")]),
                ("Énergie relative dans la bande", "FS s", [("energy", "Intégrale × durée")]),
                ("Puissance et bruit intégré sur la bande", "FS",
                 [("integral", "Excès"), ("band_noise", "Bruit estimé")])]):
            p = plot(title, "Temps depuis le premier cycle (s)", unit)
            layout.addWidget(p, i//2, i%2)
            for (key, label), color in zip(keys, (CYAN, AMBER)):
                y = np.array([self.associated.get(k, {}).get("result", {}).get(key)
                              for k in range(len(self.records))], dtype=float)
                if np.isfinite(y).any():
                    first, last = np.flatnonzero(np.isfinite(y))[[0, -1]]
                    p.plot(self.seconds[first:last+1], y[first:last+1], name=label,
                           symbol="o", symbolSize=6, symbolBrush=color,
                           pen=color, connect="finite")

    def select(self, row, *_):
        if row < 0:
            return
        record = self.records[row]
        for marker in self.cursor:
            marker.setValue(self.seconds[row])
        self.notice.setText(f"{record['source_file']}    ·    {record['utc']}    ·    "
                            f"Doppler au centre du disque {record['doppler_hz']:+g} Hz    ·    "
                            "DT est diagnostique. Le journal seul ne fournit ni signal émis ni phase.")
        self.profile.clear()
        linked = self.associated.get(row)
        if linked:
            result = linked["result"]
            arrays = self._arrays(row, linked)
            x = arrays["frequency_a_hz"]
            for key, label, color in (("psd_fs_hz", "DSP reçue", AMBER), ("net_fs_hz", "Excès", CYAN)):
                self.profile.plot(x, arrays[key], name=label, pen=color)
            for limit in result["band_hz"]:
                self.profile.addLine(x=limit, pen=pg.mkPen(PINK, style=C.Qt.DashLine))
            marker = result["predicted_hz"]
            if marker is not None:
                self.profile.addLine(x=marker, pen=GREEN)
            delay = result["delay_status"]
            if result["delay_s"] is not None:
                delay = f"Retard externe {result['delay_s']:.6g} ± {result['delay_sigma_s']:.3g} s"
            self.status.setText(
                f"Centre {_text(result['center_hz'])} Hz   ·   mi-hauteur {_text(result['width_hz'])} Hz"
                f"   ·   énergie {result['energy']:.5g} ± {result['energy_sigma']:.3g} FS s"
                f"   ·   bruit {result['noise_psd']:.5g} FS/Hz\n{delay}   ·   {linked['session']}")
        else:
            self.status.setText("Retard indisponible · aucune référence d’émission. "
                                "Associer les IQ de A pour mesurer largeur et énergie sur un cycle.")
        self.raw.setPlainText(json.dumps(dict(journal=record, association=linked), indent=2, ensure_ascii=False))

    def _arrays(self, row, linked):
        if row in self.profiles:
            return self.profiles[row]
        try:
            with np.load(self.main.sessions/linked["session"]/linked["data"], allow_pickle=False) as archive:
                return dict(archive)
        except (OSError, ValueError, KeyError) as exc:
            self.notice.setText(f"Profil archivé indisponible · {exc}")
            return dict(frequency_a_hz=[], psd_fs_hz=[], net_fs_hz=[])

    def _attach(self):
        main = self.main
        if main.jobs:
            raise ValueError("Terminer la réduction en cours avant une nouvelle association")
        i = self.table.currentRow()
        record = self.records[i]
        frame = main.selection()
        setup = CycleSetup(self, frame, record, main.cfg.a, main.pick["a_hz"])
        if not setup.exec_():
            return
        params = setup.settings()
        context = main.context()

        def run():
            from .storage import Reader
            result, arrays = measure_cycle(frame, record, **params)
            stop = int(result["wsjt"]["iq_reference"]["stop"])
            used = frame.slice(frame.first, stop)
            path = publish_selection(main, used, "EME", params, result, arrays, context=context)
            saved, = Reader(path).results()
            return dict(session=path.name, data=saved["data"], result=saved), arrays

        task = Task(main, run)
        main.jobs.append(task)
        self.attach.setEnabled(False)
        self.status.setText("Intégration de la bande et des témoins…")
        task.result.connect(lambda pair: self._show_result(i, *pair))
        task.problem.connect(lambda text: self.status.setText("⚠ " + text))
        task.finished.connect(lambda: main.jobs.remove(task))
        task.finished.connect(lambda: self.attach.setEnabled(True))
        task.start()

    def _show_result(self, row, link, arrays):
        self.associated[row] = link
        self.profiles = {row: arrays}
        self.table.item(row, 12).setText("Oui")
        self.table.selectRow(row)
        self.select(row)
        self._trends()
        self.tabs.setCurrentWidget(self.profile)

    def _save(self):
        path = W.QFileDialog.getSaveFileName(self, "Journal annoté", "echo.json", "JSON (*.json)")[0]
        if path:
            with Path(path).open("x", encoding="utf-8") as file:
                json.dump(dict(cycles=self.records, associations=self.associated), file,
                          allow_nan=False, ensure_ascii=False, indent=2)
            self.status.setText(f"Journal enregistré · {path}")
