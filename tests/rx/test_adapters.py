"""Trames synthétiques ancrées dans les références de docs/work/SOURCES.md."""

import json
import sys
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from deepspace import adapters as rx
from deepspace.telemetry import CatalogueEntry, PointingHistory, PointingLines, references


# Valeurs du client SDR++ test_sdbu_protocol.cpp, indépendantes du décodeur Python.
def packet(encoding=1):
    raw = bytearray(72)
    raw[:6] = b"SDBU\x02" + bytes([encoding])
    for offset, size, number in [
        (6, 2, 5), (8, 2, 72), (10, 1, 2), (12, 4, 42), (16, 8, 3),
        (32, 8, 5), (40, 8, 6), (48, 4, 7), (52, 4, 192000),
        (56, 8, 144300000), (64, 4, 2),
    ]:
        raw[offset:offset+size] = number.to_bytes(size, "big")
    payload = (np.array([0, 1, -2, 32767], "<i2") if encoding == 1
               else np.array([.25, -.5, 1, -1], "<f4"))
    return bytes(raw) + payload.tobytes()


@pytest.mark.parametrize("encoding", [1, 2])
def test_sdbu_vectors(encoding):
    frame = rx.decode_sdbu(packet(encoding), session="capture", generation="passive")
    assert frame.first == 5 and frame.end == 7 and frame.fs == 192000
    assert frame.center == 144300000 and frame.epoch == 3 and frame.stream == "42"
    assert frame.meta["server_run_id"] is None and frame.meta["generation"] == "passive"
    assert frame.meta["rf_revision"] == 7 and frame.meta["discontinuity"]
    assert frame.meta["time"]["time_domain"] == "host_monotonic"
    assert frame.meta["time"]["uncertainty_s"] is None
    expected = ([1j / 32768, (-2+32767j) / 32768] if encoding == 1
                else [.25-.5j, 1-1j])
    np.testing.assert_array_equal(frame.iq, expected)


@pytest.mark.parametrize("offset,value", [(0, 0), (4, 1), (5, 0), (7, 16), (9, 70),
                                          (10, 0), (11, 1), (15, 0), (67, 0), (71, 3)])
def test_bad_header(offset, value):
    data = bytearray(packet())
    data[offset] = value
    with pytest.raises(ValueError):
        rx.decode_sdbu(data)


def test_damaged_and_mismatched_packets():
    for raw in [b"", packet()[:-1], packet()+b"\x00", packet(2)[:-8]]:
        with pytest.raises(ValueError):
            rx.decode_sdbu(raw)
    with pytest.raises(ValueError):
        rx.decode_sdbu(packet(), expected_format="CF32")


def pointing(index=1, name="Test", stream="simulation"):
    stamp = f"2026-12-26T14:30:{index:02}Z"
    doppler = dict(factor=.99999, radial_velocity_km_s=2.99792458,
                   sample_utc=stamp, source="simulation", quality="modeled", reason=None)
    target = dict(name=name, object_type="Spacecraft", sequence=index, az_deg=20.,
                  el_deg=15., age_s=0., sample_at=stamp, distance_km=15000.,
                  visible=True, occultation={"state": "clear"}, above_horizon=True,
                  next_event={"kind": "LOS", "at": None}, reason=None, doppler=doppler)
    return dict(type="pointing", version=1, session_id="run", sequence=index,
                published_at=stamp, stream=stream, target=target,
                antenna={"az_deg": 21., "el_deg": 15.},
                setpoint={"az_deg": 20., "el_deg": 15., "target_sequence": index},
                error={"az_deg": 1., "el_deg": 0.}, tracking_state="tracking")


def test_tcp_boundaries_and_errors():
    line = json.dumps(pointing(name="Écho"), ensure_ascii=False).encode() + b"\n"
    reader = PointingLines()
    cut = line.index(b"\xc3")+1
    assert reader.feed(line[:cut]) == []
    received = reader.feed(line[cut:] + line)
    assert received == [pointing(name="Écho")] * 2
    for bad in [b"bad\n", b"x"*65536, b"{}\n", b"[]\n", b'{"a":NaN}\n',
                json.dumps(dict(pointing(), version=2)).encode() + b"\n"]:
        with pytest.raises(ValueError):
            PointingLines().feed(bad)


def test_doppler_limits_and_target_generation():
    history = PointingHistory()
    t = history.add(pointing())
    first = history.at(t)
    assert first["factor"] == .99999 and not first["stale"]
    assert first["message"]["error"]["az_deg"] == 1.
    assert first["message"]["target"]["distance_km"] == 15000
    assert history.at(None)["factor"] is None
    assert history.at(t-1)["factor"] is None
    assert history.at(t+1.6)["stale"]
    assert history.at(t+3.1)["factor"] is None
    history.add(pointing(2))
    ts, hz = history.table(1_000_000)
    assert ts == (t, t+1) and hz == (999990., 999990.)
    history.add(pointing(3, name="Moon"))
    assert history.at(t+2)["generation"] != first["generation"]
    assert history.at(t+2)["target"] == "Moon" and history.at(t)["target"] == "Test"
    with pytest.raises(ValueError):
        history.table(1_000_000)
    history.add(pointing(4, name="Moon", stream="live"))
    assert history.at(t+3)["generation"] != history.at(t+2)["generation"]


def test_catalogue_and_reference():
    original = CatalogueEntry("X", 8.4e9, "test", 0, 10, aliases=("probe",), band="X")
    manual = original.override(8.4e9 + 1, at=3)
    both = json.loads(json.dumps([original.record(), manual.record()]))
    assert both[0]["hz"] == 8.4e9 and both[1]["hz"] == 8.4e9+1
    assert both[1]["source"] == "manual" and both[1]["overrides"] == both[0]
    with pytest.raises(ValueError):
        original.value_at(11)
    assert references() == []
    event, = references("docs/examples/ReferenceEvent.json")
    assert event["status"] == "holdover" and event["physical_utc"] is None
    assert event["uncertainty_s"] is None and "phase" not in event



def test_udp_passive(monkeypatch):
    net = MagicMock()
    net.__enter__.return_value = net
    net.recvfrom.side_effect = [(b"bad", ("127.0.0.1", 1)),
                                (packet(), ("127.0.0.1", 1))]
    monkeypatch.setattr(rx.socket, "socket", lambda *args: net)
    errors = []
    data = rx.udp_frames(threading.Event(), on_error=errors.append)
    frame = next(data)
    data.close()
    assert frame.first == 5 and len(errors) == 1
    net.send.assert_not_called()
    net.sendto.assert_not_called()
    net.sendall.assert_not_called()


def test_subscription_lease(monkeypatch):
    socket = MagicMock()
    socket.__enter__.return_value = socket
    requests = []
    socket.sendall.side_effect = lambda data: requests.append(json.loads(data))

    def reply(_size):
        request = requests[-1]
        assert request["api_version"] == 1
        results = {
            "hello": dict(role="read", run_id="foo", heartbeat_interval_s=5),
            "list_sources": {"items": [{"source_id": "receiver"}]},
            "list_profiles": {"items": [{"profile_id": "A", "profile_revision": 9}]},
            "subscribe": dict(subscription_id="id", profile_id="A", profile_revision=9,
                              wire_stream_id=42, effective={"sample_format": "ci16_le"}),
            "heartbeat": {"state": "RUNNING"},
            "unsubscribe": {"subscription_id": "id"}, "goodbye": {"closed": True},
        }
        return json.dumps(dict(request_id=request["request_id"], ok=True,
                               result=results[request["method"]])).encode() + b"\n"

    socket.makefile.return_value.readline.side_effect = reply
    monkeypatch.setattr(rx.socket, "create_connection", lambda *a, **k: socket)
    with rx.BridgeClient() as client:
        assert client.discover()[0][0]["source_id"] == "receiver"
        result = client.subscribe("receiver", "A", 9, 7355)
        assert result["wire_stream_id"] == 42 and client.run_id == "foo"
        client.heartbeat()
    assert [r["method"] for r in requests] == [
        "hello", "list_sources", "list_profiles", "subscribe", "heartbeat",
        "unsubscribe", "goodbye"]
    assert requests[3]["params"] == dict(source_id="receiver", profile_id="A",
                                         profile_revision=9, port=7355, transport="udp_unicast")


def test_soapy_simulated(monkeypatch):
    device = MagicMock()
    device.getNumChannels.return_value = 1
    device.getFrequency.return_value = 144000010.
    device.getSampleRate.return_value = 48000.
    device.getBandwidth.return_value = 42000.
    device.getGain.return_value = 12.
    device.getGainMode.return_value = False
    device.getAntenna.return_value = "ANT"
    device.getClockSource.return_value = "internal"
    device.setAntenna.side_effect = RuntimeError("refus du pilote")
    device.activateStream.return_value = 0
    device.readStream.side_effect = [
        SimpleNamespace(ret=2, flags=0, timeNs=0),
        SimpleNamespace(ret=-4, flags=0, timeNs=0),
        SimpleNamespace(ret=3, flags=4, timeNs=3000000),
    ]
    api = SimpleNamespace(SOAPY_SDR_RX=1, SOAPY_SDR_CF32="CF32", SOAPY_SDR_TIMEOUT=-1,
                          SOAPY_SDR_OVERFLOW=-4, SOAPY_SDR_HAS_TIME=4, SOAPY_SDR_END_ABRUPT=8,
                          Device=MagicMock(return_value=device))
    monkeypatch.setitem(sys.modules, "SoapySDR", api)
    err = []
    source = rx.soapy_frames(threading.Event(), device="driver=test", settings={
        "fs": 48000, "center": 144000000., "antenna": "other"
    }, on_error=err.append)
    a, b = next(source), next(source)
    source.close()
    assert a.meta["center_hz_requested"] == 144000000. and a.center == 144000010.
    assert a.meta["time"]["time_domain"] == "unknown"
    assert b.meta["time"]["time_domain"] == "device_relative"
    assert b.meta["discontinuity"] and b.epoch != a.epoch
    assert "refus du pilote" in str(err) and "overflow" in str(err)
    device.setSampleRate.assert_called_once_with(1, 0, 48000)
    device.closeStream.assert_called_once()
    device.deactivateStream.assert_called_once()



def test_udp_epochs(monkeypatch):
    net = MagicMock()
    net.__enter__.return_value = net
    second = bytearray(packet())
    second[23] = 4
    next_packet = bytearray(second)
    next_packet[7], next_packet[31], next_packet[39] = 1, 1, 7
    net.recvfrom.side_effect = [(bytes(p), ("127.0.0.1", 1))
                                for p in (packet(), second, packet(), next_packet)]
    monkeypatch.setattr(rx.socket, "socket", lambda *args: net)
    errors = []
    data = rx.udp_frames(threading.Event(), on_error=errors.append)
    frames = [next(data) for _ in range(3)]
    data.close()
    assert [f.epoch for f in frames] == [3, 4, 4]
    assert len(errors) == 1 and frames[-1].first == 7


def test_pointing_fragmented_disconnect_resume(monkeypatch):
    server = MagicMock()
    server.__enter__.return_value = server
    first = json.dumps(pointing()).encode() + b"\n"
    second = json.dumps(pointing(2)).encode() + b"\n"
    server.recv.side_effect = [first[:13], first[13:]+b"incomplete", b"", second]
    monkeypatch.setattr(rx.socket, "create_connection", lambda *a, **k: server)
    error = []
    stop = MagicMock()
    stop.is_set.return_value = False
    source = rx.pointing_frames(stop, on_error=error.append)
    assert [next(source)["sequence"] for _ in range(2)] == [1, 2]
    source.close()
    assert error == ["Antrack déconnecté"]
    server.send.assert_not_called()
    server.sendall.assert_not_called()


def test_pointing_attach_without_extrapolation():
    from deepspace.live import associate, pointing_law, pointing_summary
    from deepspace.model import Frame
    from deepspace.dsp import Engine, Config
    history = PointingHistory()
    history.add(pointing(1, stream="live"))
    t = history.add(pointing(2, stream="live"))
    clock = dict(time_domain="unix_utc", sample_anchor="2000", time_anchor_s=t)
    iq = Frame(np.ones(2000, np.complex64), 2000, 2000, 1e6, meta={"time": clock})
    target = CatalogueEntry("Test", 1e6, "test").record()
    unqualified = associate(iq, history, target)
    assert unqualified.meta["antrack"]["target"]["name"] == "Test"
    with pytest.raises(ValueError):
        pointing_law(unqualified)
    tagged = associate(iq, history, target, utc_error_s=.05)
    assert "live" in pointing_summary(tagged)
    model = pointing_law(tagged)
    assert model.target == "Test"
    assert model.evaluate(.5)[0] == pytest.approx(-10)
    assert model.valid(1.) and not model.valid(1.01)
    engine = Engine(Config(model, 1))
    a, b, _ = engine.process(tagged)
    assert a and not b and engine.reason
    history.add(pointing(3, name="Moon", stream="live"))
    clock["time_anchor_s"] = t + 1
    mismatched = associate(iq, history, target, utc_error_s=.05)
    with pytest.raises(ValueError, match="Cible"):
        pointing_law(mismatched)


def test_dialog_roundtrip(monkeypatch):
    from PyQt5 import QtWidgets as W
    from deepspace.sources_ui import SourceDialog
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = W.QApplication.instance() or W.QApplication([])
    dlg = SourceDialog(None, {})
    dlg.show()
    app.processEvents()
    assert dlg.values()["bridge"]["subscription"] is None
    dlg.target.setText("Test")
    dlg.hz.setText("8400000000")
    dlg.enable.setChecked(True)
    dlg.subscribe.setChecked(True)
    dlg.source.setEditText("demo")
    dlg.profile.setEditText("A")
    dlg.revision.setValue(7)
    values = json.loads(json.dumps(dlg.values()))
    assert values["bridge"]["subscription"]["profile_revision"] == 7
    assert values["antrack"]["enabled"]
    assert values["target"]["hz"] == 8400000000
    dlg.close()
    other = SourceDialog(None, values)
    assert other.values() == values
    other.name.setCurrentText("SoapySDR")
    other.options["gain"].setText("32")
    other.agc.setCurrentIndex(2)
    with pytest.raises(ValueError, match="AGC"):
        other.values()
    other.close()
    app.processEvents()
