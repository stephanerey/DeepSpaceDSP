"""Inventaire partagé SoapySDR, sans pilote ni périphérique physique."""
from threading import Event, get_ident
from time import monotonic
from types import SimpleNamespace

import pytest
from PyQt5 import QtCore as C, QtTest, QtWidgets as W

from deepspace import adapters, discovery, sources_ui
from deepspace.radio_ui import RadioInspector
from deepspace.sources_ui import SourceDialog


def wait_for(predicate):
    deadline = monotonic() + 3
    while not predicate() and monotonic() < deadline:
        QtTest.QTest.qWait(10)
    assert predicate()


@pytest.fixture
def bench(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = W.QApplication.instance() or W.QApplication([])
    cache = discovery.Inventory(app)
    monkeypatch.setattr(app, "_soapy_inventory", cache, raising=False)
    scans, probes = [], []
    gate = Event()
    gate.set()
    driver = SimpleNamespace(items=[{"driver":"test", "serial":"1"}], error=None)

    def scan():
        scans.append(get_ident())
        assert gate.wait(4)
        if driver.error:
            raise RuntimeError(driver.error)
        return driver.items

    def probe(selector, channel):
        probes.append((selector, channel))
        return {"channels":4, "fields":{}, "effective":{}}

    monkeypatch.setattr(adapters, "soapy_devices", scan)
    monkeypatch.setattr(adapters, "soapy_capabilities", probe)
    monkeypatch.setattr(sources_ui, "soapy_capabilities", probe)
    monkeypatch.setattr(discovery, "interactive", lambda: True)
    host = W.QWidget()
    yield SimpleNamespace(host=host, cache=cache, driver=driver, scans=scans, probes=probes, gate=gate)
    gate.set()
    cache.stop()
    host.close()
    host.deleteLater()
    cache.deleteLater()
    C.QCoreApplication.sendPostedEvents(None, C.QEvent.DeferredDelete)


def test_prewarm_and_both_windows_share_one_scan(bench):
    b = bench
    b.driver.items += [{"serial":"1", "driver":"test"}, {"driver":"other"}]
    b.gate.clear()
    discovery.prewarm()
    wait_for(lambda: b.scans)
    settings = dict(name="SoapySDR", soapy=dict(device="driver=saved", channel=3))
    ui = RadioInspector(b.host, W.QWidget())
    starts = []
    ui.startRequested.connect(starts.append)
    ui.set_source(settings, False)
    ui.show_radio()
    dlg = SourceDialog(b.host, settings)
    assert b.cache.running and not dlg.open_button.isEnabled() and not ui.probe.isEnabled()
    dlg.device.lineEdit().selectAll()
    QtTest.QTest.keyClicks(dlg.device.lineEdit(), "driver=manual")
    dlg.channel.setValue(2)
    discovery.prewarm()
    b.gate.set()
    wait_for(lambda: not b.cache.running)
    assert len(b.scans) == 1 and b.scans[0] != get_ident()
    assert dlg.device.count() == ui.device.count() == 2
    assert (dlg.device.currentText(), dlg.channel.value()) == ("driver=manual", 2)
    assert (ui.device.currentText(), ui.channel.value()) == ("driver=saved", 3)
    assert dlg.open_button.isEnabled() and ui.probe.isEnabled()
    assert not starts and not b.probes
    second = SourceDialog(b.host, {"name":"SoapySDR"})
    assert second.device.currentText() == "driver=test,serial=1"
    assert not b.cache.running and len(b.scans) == 1
    ui.probe.click()
    wait_for(lambda: not ui.probing)
    dlg.probe.click()
    wait_for(lambda: not dlg.job)
    assert b.probes == [("driver=saved", 3), ("driver=manual", 2)] and not starts


def test_open_during_first_event_loop_tick(bench):
    discovery.prewarm()
    # L'inventaire est revenu avant que la boucle Qt ne traite le premier timeout.
    bench.cache.timer.stop()
    wait_for(lambda: not bench.cache.results.empty())
    dlg = SourceDialog(bench.host, {"name":"SoapySDR"})
    assert dlg.device.currentText() == "driver=test,serial=1"
    assert not bench.cache.running and len(bench.scans) == 1


def test_empty_then_refresh_and_busy_device_preserve_edits(bench):
    b = bench
    b.driver.items = []
    dlg = SourceDialog(b.host, {"name":"SDRBridge"})
    dlg.name.setCurrentText("SoapySDR")
    wait_for(lambda: not b.cache.running)
    assert "Aucun SDR" in dlg.device_status.text()
    ui = RadioInspector(b.host, W.QWidget())
    ui.show_radio()
    b.driver.items = [{"driver":"found"}]
    ui.detect.click()
    wait_for(lambda: not b.cache.running)
    assert dlg.device.currentText() == ui.device.currentText() == "driver=found"
    dlg.device.lineEdit().selectAll()
    QtTest.QTest.keyClick(dlg.device.lineEdit(), C.Qt.Key_Backspace)
    ui.channel.setValue(2)
    b.driver.error = "Récepteur occupé"
    dlg.detect.click()
    wait_for(lambda: not b.cache.running)
    assert "occupé" in dlg.device_status.text() and "occupé" in ui.status.text()
    assert ui.device.count() == 1 and dlg.open_button.isEnabled()
    b.driver.error = None
    b.driver.items = [{"driver":"other"}]
    ui.detect.click()
    wait_for(lambda: not b.cache.running)
    assert dlg.device.currentText() == ""
    assert ui.device.currentText() == "driver=found" and ui.channel.value() == 2
    assert "occupé" not in dlg.device_status.text() and not b.probes and len(b.scans) == 4


def test_no_scan_or_probe_while_live(bench):
    b = bench
    b.host.pipe = SimpleNamespace(live=True, done=Event())
    settings = dict(name="SoapySDR", soapy=dict(device="driver=saved", channel=2))
    dlg = SourceDialog(b.host, settings)
    ui = RadioInspector(b.host, W.QWidget())
    ui.show_radio()
    for window in (dlg, ui):
        assert not window.probe.isEnabled() and not window.detect.isEnabled()
    ui.set_source(settings, True)
    ui.show_radio()
    ui._detect()
    ui._probe()
    dlg._enumerate()
    dlg._probe()
    assert not b.cache.running and not b.scans and not b.probes
    b.host.pipe.done.set()
    ui.set_source(settings, False)
    ui.show_radio()
    wait_for(lambda: not b.cache.running)
    assert len(b.scans) == 1 and ui.device.currentText() == "driver=saved"


def test_quit_while_scan_is_in_flight(bench):
    b = bench
    b.gate.clear()
    discovery.prewarm()
    wait_for(lambda: b.scans)
    updates = []
    b.cache.changed.connect(lambda: updates.append(True))
    b.cache.stop()
    assert not b.cache.running and not b.cache.timer.isActive()
    b.gate.set()
    wait_for(lambda: not b.cache.results.empty())
    b.cache._receive()
    discovery.prewarm()
    assert not updates and b.cache.devices is None and len(b.scans) == 1


def test_no_automatic_scan_in_automated_runs(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = W.QApplication.instance() or W.QApplication([])
    assert app and not discovery.interactive()
    monkeypatch.setattr(W.QApplication, "platformName", lambda: "windows")
    assert not discovery.interactive()
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    for option in ("--quitter-ms=20", "--capture-ecran"):
        monkeypatch.setattr(discovery.sys, "argv", ["main.py", "--simulation", option])
        assert not discovery.interactive()
    monkeypatch.setattr(discovery.sys, "argv", ["main.py", "--simulation"])
    assert discovery.interactive()


def test_audio_devices_do_not_mask_missing_sdr_or_take_priority(bench):
    audio = {"driver":"audio", "device":"line"}
    bench.driver.items = [audio]
    dlg = SourceDialog(bench.host, {"name":"SoapySDR"})
    wait_for(lambda: not bench.cache.running)
    assert "audio uniquement" in dlg.device_status.text()
    assert "aucun SDR" in dlg.device_status.text()
    bench.driver.items = [audio, {"driver":"sdrplay"}, audio]
    dlg.detect.click()
    wait_for(lambda: not bench.cache.running)
    assert dlg.device.currentText()=="driver=audio,device=line"
    fresh = SourceDialog(bench.host, {"name":"SoapySDR"})
    assert fresh.device.count()==2 and fresh.device.currentText()=="driver=sdrplay"
    assert "1 SDR + 1 audio" in fresh.device_status.text()
    assert not bench.probes and len(bench.scans)==2
