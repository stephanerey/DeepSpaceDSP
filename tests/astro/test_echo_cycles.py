"""M09. Interchange WSJT-X Echo et mesure sur la copie de deux cycles IQ simulés."""

from dataclasses import replace
from hashlib import sha256
import json
from time import monotonic

import numpy as np
import pytest

from deepspace.echoes import measure_cycle
from deepspace.spectroscopy import import_wsjt
from tools.check_echo import DAY, FIXED, SECOND, MFSK, PARAMS, REFERENCE, fixture


@pytest.fixture
def journal(tmp_path):
    path = tmp_path/"cycles.txt"
    path.write_text("UTC Hour Level Doppler Width N Q DF SNR dBerr DT TS EchoMsg\n"
                    + "\n".join([FIXED, SECOND, MFSK]), encoding="utf-8-sig")
    return path


def test_manual_mfsk_diagnostic(journal):
    first, second, mfsk = import_wsjt(journal, DAY)
    assert first["line"] == 2 and second["cycles"] == 2
    assert first["audio_peak_hz"] == 1499. and first["diagnostic_dt_s"] is None
    assert mfsk["layout"] == "MFSK" and mfsk["diagnostic_dt_s"] == .05
    assert mfsk["tone_spacing_hz"] == 30 and mfsk["echo_message"] == "DL3WDG"
    assert mfsk["delay_s"] is mfsk["phase"] is None
    assert mfsk["sha256"] == sha256(journal.read_bytes()).hexdigest()
    for line in (MFSK.replace("DL3WDG", "A!*"), MFSK.replace("0.05 30", "0.05 0"),
                 MFSK.replace("8.3600", "7.0000"), MFSK+" ?", MFSK.replace("0.05", "NaN")):
        journal.write_text(line, encoding="utf-8")
        with pytest.raises(ValueError):
            import_wsjt(journal, DAY)


def test_same_energy_and_width_on_two_iq_cycles(journal):
    records = import_wsjt(journal, DAY)
    results = []
    for j, width in enumerate((10., 40.)):
        frame = fixture(width, j)
        result, arrays = measure_cycle(frame, records[j], **PARAMS)
        results.append(result)
        assert np.array_equal(arrays["frequency_a_hz"], np.arange(-150., 150.25, .5))
        assert result["duration_s"] == 2 and result["fft_count"] == 1
        assert result["delay_s"] is None and result["predicted_hz"] == 0
        assert result["center_hz"] == pytest.approx(0, abs=.001)
        assert result["width_hz"] == pytest.approx(width, abs=.001)
        assert result["integral"] == pytest.approx(.001, rel=1e-5)
        assert result["band_noise"] == pytest.approx(2e-6 * 200.5, rel=1e-5)
        assert result["wsjt"]["iq_reference"]["sha256"] == sha256(frame.iq).hexdigest()
        assert records[j]["iq_reference"] is None
        noisy, _ = measure_cycle(fixture(width, j, True), records[j], **PARAMS)
        assert noisy["energy_sigma"] > 0 and noisy["width_sigma_hz"] > 0
    assert abs(results[0]["energy"]/results[1]["energy"]-1) < .01
    assert results[0]["peak"]/results[1]["peak"] == pytest.approx(4, rel=.001)


@pytest.mark.parametrize("change", [{"tx_utc":None}, {"rx_utc":DAY+"T04:35:11Z"},
    {"qualified": False}, {"clocks_aligned": False}, {"timing_source": ""},
    {"waveform": ""}, {"instrumental_sigma_s": None}, {"tx_utc": "2000-01-01T04:35:07"}])
def test_delay_refusal_preserves_energy(journal, change):
    record = import_wsjt(journal, DAY)[1]
    result, _ = measure_cycle(fixture(40, 1), record, tx_reference={**REFERENCE, **change}, **PARAMS)
    assert result["delay_s"] is result["delay_sigma_s"] is None
    assert "indisponible" in result["delay_status"] and result["energy"] > 0


def test_delay_external_and_domain(journal):
    frame = fixture(40, 1)
    records = import_wsjt(journal, DAY)
    args = dict(PARAMS, tx_reference=REFERENCE)
    result, _ = measure_cycle(frame, records[1], **args)
    assert result["delay_s"] == 2.5 and result["delay_sigma_s"] == pytest.approx(.005)
    unqualified, _ = measure_cycle(replace(frame, meta={}), records[1], **args)
    assert unqualified["delay_s"] is None
    with pytest.raises(ValueError, match="six secondes"):
        measure_cycle(frame, records[2], **args)
    with pytest.raises(ValueError, match="disque"):
        measure_cycle(frame, records[1], **dict(args, half_signal_hz=15.))
    with pytest.raises(ValueError, match="EME"):
        measure_cycle(frame, records[1], **dict(args, path="one_way"))
    with pytest.raises(ValueError, match="voie A"):
        measure_cycle(replace(frame, stream="B"), records[1], **args)
    with pytest.raises(ValueError, match="sites"):
        measure_cycle(frame, records[1], **dict(args, path="bistatic"))


def test_cycle_journal_ui_and_export(journal, monkeypatch, tmp_path):
    from PyQt5 import QtWidgets as W
    from deepspace.astro_ui import import_echo
    from deepspace.echo_ui import CycleSetup
    from deepspace.storage import Reader
    from deepspace.dsp import Config, FFT

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = W.QApplication.instance() or W.QApplication([])
    main = W.QMainWindow()
    main.windows, main.jobs, main.sessions = [], [], tmp_path
    main.selection = lambda: fixture(10, 0)
    main.pick = {"a_hz": 0.}
    main.cfg = Config(a=FFT(1024))
    main.context = lambda: {"provenance": "simulation"}
    main.guard = lambda fn: fn()
    monkeypatch.setattr(W.QFileDialog, "getOpenFileName", lambda *args: (str(journal), ""))
    monkeypatch.setattr(W.QInputDialog, "getText", lambda *args: (DAY, True))
    monkeypatch.setattr(CycleSetup, "exec_", lambda _: W.QDialog.Accepted)
    dlg = import_echo(main)
    app.processEvents()
    assert dlg.table.rowCount() == 3 and "indisponible" in dlg.status.text()
    dlg.attach.click()
    deadline = monotonic()+8
    while main.jobs and monotonic() < deadline:
        app.processEvents()
    assert not main.jobs and 0 in dlg.associated, dlg.status.text()
    row = dlg.associated[0]
    reader = Reader(tmp_path/row["session"])
    assert np.array_equal(reader.extract(0, 1024), main.selection().iq)
    assert row["result"]["wsjt"]["line"] == 2
    assert row["result"]["delay_s"] is None and row["result"]["energy"] > 0
    dlg.table.selectRow(2)
    assert "DL3WDG" in dlg.raw.toPlainText()
    path = tmp_path/"summary.json"
    monkeypatch.setattr(W.QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
    dlg._save()
    summary = json.loads(path.read_bytes())
    assert summary["associations"]["0"] == row and len(summary["cycles"]) == 3
    dlg.close()
    main.close()
    app.processEvents()
