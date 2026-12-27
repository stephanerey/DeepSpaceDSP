"""RX contract tests. Work on temporary copies, never alter the PRD example."""
import json
from pathlib import Path
import shutil
import struct
import wave

import numpy as np
import pytest

from deepspace.storage import Reader, Writer, Replay, Range, estimate
from deepspace import formats

EXAMPLE = Path("docs/examples/cas_01")
FIRST = 2**53 + 1


def test_cas_01():
    session = Reader(EXAMPLE)
    assert session.context["rf"]["lo_chain"][0]["lo_hz"] == 8_300_000_000
    assert Range.parse(session.parts[0]) == Range(FIRST, FIRST + 4000)
    assert len(session.events) == 2
    frame, = session.frames()
    assert frame.first == FIRST and frame.t0 == 0 and frame.fs == 2000
    assert frame.center == 100_000_000 and frame.gain is None
    assert frame.meta["time"]["utc"] is None
    expected = session.results()[0]
    settings = session.analyses()[0]
    np.testing.assert_array_equal(frame.iq, np.tile([0.5, 0.5j, -0.5, -0.5j], 1000))
    nco = settings["nco"]
    a = np.fft.fftfreq(4000, 1 / frame.fs)[np.argmax(abs(np.fft.fft(frame.iq)))]
    assert a == expected["f_A_hz"] == 500
    assert a + frame.center + 8.3e9 == expected["sky_hz"]
    phase = nco["sign"] * 2j * np.pi * nco["q_hz"] * np.arange(4000) / frame.fs
    b = np.fft.fft(frame.iq * np.exp(phase)) / 4000
    assert np.argmax(abs(b)) == expected["f_B_hz"] == 0
    assert abs(b[0])**2 == pytest.approx(expected["power_FS"])
    assert 20*np.log10(abs(b[0])) == pytest.approx(expected["power_dBFS"])
    assert frame.fs / len(frame.iq) == expected["enbw_hz"]


@pytest.mark.parametrize("damage", ["truncated", "iq", "order", "float", "schema",
                                    "sha256", "sha512", "external", "wrong_rate",
                                    "wrong_identity", "offset", "result", "bounds"])
def test_negative_variants(tmp_path, damage):
    folder = shutil.copytree(EXAMPLE, tmp_path / "copy")
    data = folder / "A-0001.sigmf-data"
    files = ("session.json", "parts.jsonl", "A-0001.sigmf-meta",
             "results/RES-A/measurement.json")
    doc, part, sig, result = records = [
        json.loads((folder / f).read_text(encoding="utf-8")) for f in files
    ]
    match damage:
        case "truncated":
            data.write_bytes(data.read_bytes()[:-8])
        case "iq":
            vals = np.fromfile(data, "<f4").reshape(-1, 2)
            vals[:, ::-1].tofile(data)
        case "order":
            doc["segments"][0]["example_frame"]["order"] = "QI"
        case "float":
            part["source_start"] = float(FIRST)
        case "schema":
            doc["schema"] = "session/2.0"
        case "sha256":
            part["sha256"] = "0"*64
        case "sha512":
            sig["global"]["core:sha512"] = "f"*128
        case "external":
            part["file"] = "../A-0001.sigmf-data"
        case "wrong_rate":
            sig["global"]["core:sample_rate"] = 100
        case "wrong_identity":
            part["session_id"] = "other"
        case "offset":
            sig["captures"][0]["core:sample_start"] = 1
        case "result":
            result["analysis_id"] = "other"
        case "bounds":
            result["used"][0]["source_end_exclusive"] = str(FIRST + 4001)
    for f, record in zip(files, records):
        (folder / f).write_text(json.dumps(record) + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        Reader(folder)


def test_volume():
    profile = {"A": (2e6, 4), "B": (2e3, 8)}
    budget = estimate(8*3600, profile, 95_000_000_000)
    assert budget["bytes"] == 230_860_800_000
    assert budget["required"] == 253_946_880_000
    assert not budget["enough"]
    assert estimate(60, {"B": profile["B"]}, 2_000_000)["warning"]


@pytest.fixture
def tone():
    from deepspace.model import Frame
    return Frame(np.array([.5, .5j, -.5, -.5j]*500, np.complex64), 100, 2000, 100e6,
                 origin=100, gain=12, meta={"time": {"time_domain": "utc_qualified",
                 "utc": "2026-01-02T03:04:05.000Z", "uncertainty_s": 0.0001}})


def test_dual_capture_selection_and_context(tmp_path, tone):
    from dataclasses import replace
    cfg = dict(provenance="simulation", target={"id": "T"}, formats={"A": "ci16_le"})
    with Writer(tmp_path, cfg, rotate_s=.2) as writer:
        cfg["target"]["id"] = "new"
        writer.write(tone.slice(100, 630))
        writer.event(530, "pointing", target="T", position=[12, 42])
        writer.write(tone.slice(630, 2100))
        writer.write(replace(tone, iq=tone.iq[::10], fs=200, center=None, stream="B"), "B", 10)
    r = Reader(tmp_path)
    assert r.context["target"]["id"] == "T"
    assert r.events[1]["position"] == [12, 42]
    assert len(r.parts) == 10 and r.parts[0]["bytes"] == 1600
    assert r.parts[2]["time_start_s"] == pytest.approx(.4)
    header = json.loads((tmp_path / r.parts[2]["metadata"]).read_text())
    assert header["captures"][0]["core:datetime"] == "2026-01-02T03:04:05.400000Z"
    assert np.array_equal(r.extract(412, 639), tone.iq[312:539])
    assert np.array_equal(r.extract(411, 639, "B"), tone.iq[320:539:10])
    assert all(f.gain == 12 and f.meta["time"]["uncertainty_s"] == .0001
               for f in r.frames(block=127))
    player = Replay(r, 480, 520, speed=4, loop=True, block=30)
    assert player.poll(0).first == 480
    assert player.poll(.001) is None
    player.paused = True
    assert player.poll(.003) is None
    player.paused = False
    assert player.poll(.004).first == 500
    assert player.poll(.008).first == 480 and player.generation == 2
    player.seek(509)
    assert player.generation == 3 and player.poll(.01).count == 11


def test_results(tmp_path, tone):
    with Writer(tmp_path, {"provenance": "simulation"}) as writer:
        writer.write(tone)
    r = Reader(tmp_path)
    first = r.save_analysis({"law": {"q_hz": 500}, "weights": [1.]}, {"power_FS": .25},
                            {"iq": tone.iq})
    r.save_analysis({"law": {"q_hz": 510}, "weights": [.5]}, {"power_FS": .12}, parent=first)
    moved = tmp_path.with_name(tmp_path.name + "_moved")
    shutil.copytree(tmp_path, moved)
    reopened = Reader(moved)
    assert [a["law"]["q_hz"] for a in reopened.analyses()] == [500, 510]
    assert reopened.analyses()[1]["parent"] == first
    assert reopened.results()[0]["power_FS"] == .25
    with np.load(moved / reopened.results()[0]["data"], allow_pickle=False) as arrays:
        np.testing.assert_array_equal(arrays["iq"], tone.iq)
    assert len(list((moved/"results").rglob("measurement.csv"))) == 2


def test_recovery_tail_and_disk_full(tmp_path, tone, monkeypatch):
    writer = Writer(tmp_path, {}, rotate_bytes=400*8)
    writer.write(tone.slice(100, 650))
    assert writer.last_durable == {"A": 499}

    def disk_full(data):
        raise OSError("Disque plein")

    monkeypatch.setattr(writer.active["A"].stream, "write", disk_full)
    with pytest.raises(OSError, match="Disque plein"):
        writer.write(tone.slice(650, 800))
    assert writer.closed and writer.error
    with (tmp_path/"parts.jsonl").open("ab") as file:
        file.write(b'{"schema":"part')
    with pytest.raises(ValueError, match="interrompue"):
        Reader(tmp_path)
    r = Reader(tmp_path, recover=True)
    assert r.warnings and len(r.parts) == 1
    assert np.array_equal(r.extract(100, 500), tone.iq[:400])
    with pytest.raises(ValueError):
        r.extract(480, 600)
    with pytest.raises(FileExistsError):
        Writer(tmp_path, {})


def test_disjoint(tmp_path, tone):
    with Writer(tmp_path, {}) as writer:
        writer.write(tone.slice(100, 150))
        writer.write(tone.slice(155, 190))
    r = Reader(tmp_path)
    assert any(e["type"] == "gap" for e in r.events)
    with pytest.raises(ValueError):
        r.extract(140, 180)


@pytest.mark.parametrize("fmt", ["ci16_le", "cf32_le"])
def test_sigmf(tmp_path, tone, fmt):
    annotations = [{"core:sample_start": 3, "core:sample_count": 5, "core:label": "x"}]
    meta = formats.write_sigmf(tmp_path/"tone", tone, fmt, annotations)
    x = formats.read_sigmf(meta)
    assert x.center == tone.center and x.fs == tone.fs
    assert x.meta["sigmf"]["annotations"] == annotations
    np.testing.assert_array_equal(x.iq, tone.iq)
    with pytest.raises(FileExistsError):
        formats.write_sigmf(tmp_path/"tone", tone, fmt)


@pytest.mark.parametrize("fmt", ["ci16_le", "cf32_le"])
@pytest.mark.parametrize("variant", ["HDSDR", "SDR++"])
def test_wav_io(tmp_path, tone, fmt, variant):
    from scipy.io import wavfile
    paths = formats.write_wav(tmp_path/"tone.wav", tone, variant, fmt, limit=4300)
    assert len(paths) > 1 and all(p.stat().st_size <= 4300 for p in paths)
    restored = [formats.read_wav(p) for p in paths]
    assert all(x.center == tone.center and x.fs == tone.fs for x in restored)
    np.testing.assert_array_equal(np.concatenate([x.iq for x in restored]), tone.iq)
    if variant == "HDSDR":
        assert restored[0].meta["wav"]["start"] == "2026-01-02T03:04:05"
        assert paths[0].read_bytes()[36:44] == struct.pack("<4sI", b"auxi", 164)
        with pytest.warns(wavfile.WavFileWarning):
            fs, samples = wavfile.read(paths[0])
    else:
        fs, samples = wavfile.read(paths[0])
    assert fs == tone.fs and samples.shape[1] == 2
    raw = samples / 32768 if fmt == "ci16_le" else samples
    assert np.array_equal(raw[:, 0] + 1j*raw[:, 1], restored[0].iq)


def test_external_wave(tmp_path):
    p = tmp_path/"unknown.wav"
    with wave.open(str(p), "wb") as file:
        file.setparams((2, 2, 8000, 2, "NONE", "NONE"))
        file.writeframes(struct.pack("<4h", 8192, 0, 0, -8192))
    with pytest.raises(ValueError, match="inconnue"):
        formats.read_wav(p)
    raw = formats.read_wav(p, variant="SDR++")
    assert raw.center is None and raw.meta["time"]["utc"] is None
    assert np.array_equal(raw.iq, [.25, -.25j])
    p2 = tmp_path/"baseband_1420405752Hz_00-00-00_01-01-2026.wav"
    shutil.copyfile(p, p2)
    assert formats.read_wav(p2).center == 1420405752
    # Independent RIFF assembly via the standard library, auxi structure from SDRangel.
    header = p.read_bytes()
    aux = struct.pack("<4sI32xI128x", b"auxi", 164, 1_420_000_000)
    p.write_bytes(b"RIFF" + struct.pack("<I", len(header)+len(aux)-8)
                  + header[8:36] + aux + header[36:])
    assert formats.read_wav(p).center == 1_420_000_000
    with pytest.raises(ValueError):
        formats.read_wav(p, variant="SDR++")


def test_raw(tmp_path):
    file = tmp_path/"pairs.iq"
    file.write_bytes(struct.pack(">hh", -8192, 16384))
    raw = formats.read_raw(file, fmt="CS16", order="QI", endian="big", fs=25)
    assert raw.iq[0] == .5-.25j and raw.center is None
    assert raw.meta["declaration"]["endian"] == "big"
    with pytest.raises(TypeError):
        formats.read_raw(file, fmt="CS16", order="IQ", fs=25)
    with pytest.raises(ValueError):
        formats.read_raw(file, fmt="CF32", order="IQ", endian="little", fs=25)


def test_history_in_one_part(tmp_path, tone):
    from dataclasses import replace
    with Writer(tmp_path, {}) as writer:
        for i in range(3):
            meta = {"antrack": {"sequence": i, "session_id": "P", "target": "Sat"},
                    "quality": {"pointing": {"factor": 1 + .001*i, "age_s": .1}}}
            writer.write(replace(tone.slice(100+i*100, 200+i*100), meta=meta))
    r = Reader(tmp_path)
    assert len(r.parts) == 1
    frames = list(r.frames(start=150, stop=315))
    assert [f.first for f in frames] == [150, 200, 300]
    assert [f.meta["antrack"]["sequence"] for f in frames] == [0, 1, 2]
    assert frames[0].meta["quality"]["pointing"]["age_s"] == pytest.approx(.125)
    assert frames[2].meta["quality"]["pointing"]["factor"] == pytest.approx(1.002)
