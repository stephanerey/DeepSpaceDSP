"""M09. Exemple de journal et analyses IQ synthétiques. Aucun accès à une radio."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from deepspace.echoes import measure_cycle
from deepspace.model import Frame
from deepspace.spectroscopy import import_wsjt


# Cycle fixe et ligne MFSK du guide WSJT-X installé, §12.6. Deuxième cycle inventé
# pour la simulation, sur les mêmes colonnes. La date n'est pas celle des observations.
FIXED = "043503 4.5842 53.40 2219 18.0 1 10 -1 -9.8 0.5"
SECOND = "043509 4.5858 53.41 2218 68.0 2 10 0 -7.0 0.4"
MFSK = "082136 8.3600 67.99 13335 66.3 1 10 0 -7.1 0.5 0.05 30 DL3WDG"
DAY = "2000-01-01"
REFERENCE = dict(waveform_id="SIM-TX-2", waveform="1500 Hz · 2.048 s", timing_source="simulation",
                 qualified=True, clocks_aligned=True, tx_utc=DAY+"T04:35:07Z",
                 rx_utc=DAY+"T04:35:09.500Z", instrumental_sigma_s=.004)
PARAMS = dict(fft_samples=1024, center_hz=0., half_signal_hz=100., half_total_hz=150.,
              path="monostatic", sites=["SIM-A"], convention="Two-way, residual in A",
              predicted_hz=0., use_disk_spread=True)


def fixture(width, j, noisy=False):
    n, fs = 1024, 512
    f = np.fft.fftfreq(n, 1/fs)
    sigma = width/np.sqrt(8*np.log(2))
    psd = .002 + np.exp(-.5*(f/sigma)**2)/(np.sqrt(2*np.pi)*sigma)
    rng = np.random.default_rng(2026122711+j)
    if noisy:
        psd += rng.normal(0, .00015, n)
    iq = np.fft.ifft(np.sqrt(psd*n*fs*.001)*np.exp(2j*np.pi*rng.random(n)))
    clock = dict(sample_anchor="0", time_domain="utc_qualified", utc=DAY+"T04:35:03Z",
                 uncertainty_s=.003, method="simulation")
    return Frame(iq.astype(np.complex64), j*6*fs, fs, center=144e6, session="M09-simulation",
                 meta=dict(time=clock, quality={"simulated": True}))


def run(output):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if os.name == "nt":
        os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ["SystemRoot"], "Fonts"))
    from PyQt5 import QtGui as G, QtWidgets as W
    from deepspace.gui import Observatory
    from deepspace.echo_ui import EchoJournal
    from deepspace.astro_ui import publish_selection
    from deepspace.storage import Reader

    output.mkdir(parents=True)
    file = output/"simulation.txt"
    file.write_text("\n".join([FIXED, SECOND, MFSK])+"\n", encoding="utf-8")
    rows = import_wsjt(file, DAY)
    app = W.QApplication.instance() or W.QApplication([])
    app.setStyle("Fusion")
    app.setFont(G.QFont("Segoe UI", 9))
    report = dict(provenance="simulation", cycles=rows, ideal=[], noisy=[])
    with TemporaryDirectory() as root:
        win = Observatory(root)
        try:
            dialog = EchoJournal(win, rows)
            dialog.show()
            for j, width in enumerate((10., 40.)):
                config = dict(PARAMS, tx_reference=REFERENCE if j else None)
                ideal, arrays = measure_cycle(fixture(width, j), rows[j], **config)
                report["ideal"].append(ideal)
                frame = fixture(width, j, True)
                r, arrays = measure_cycle(frame, rows[j], **config)
                report["noisy"].append(r)
                path = publish_selection(win, frame, "EME", config, r, arrays,
                                         context={"provenance": "simulation"})
                saved, = Reader(path).results()
                dialog._show_result(j, dict(session=path.name, data=saved["data"], result=saved), arrays)
            dialog.tabs.setCurrentWidget(dialog.evolution)
            app.processEvents()
            assert dialog.grab().save(str(output/"dynamique.png"))
            dialog.table.selectRow(0)
            dialog.tabs.setCurrentWidget(dialog.profile)
            app.processEvents()
            assert dialog.grab().save(str(output/"spectre.png"))
            dialog.close()
        finally:
            win.close()
        app.processEvents()
    a, b = report["ideal"]
    report["relative_energy_error"] = abs(a["energy"]/b["energy"]-1)
    assert report["relative_energy_error"] <= .01 and a["delay_s"] is None
    assert b["delay_s"] == 2.5 and rows[-1]["delay_s"] is None
    (output/"report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2,
                                                 allow_nan=False)+"\n", encoding="utf-8")
    print("M09", report["relative_energy_error"], b["delay_s"], b["delay_sigma_s"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    run(parser.parse_args().output)
