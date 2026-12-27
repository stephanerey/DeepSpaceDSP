"""I01, I02 and V08. Tests use synthetic data in the test directory only."""
from dataclasses import replace
import json
import struct
import wave

import numpy as np
import pytest

from deepspace import formats
from deepspace.model import Frame
from deepspace.storage import Catalog, Reader, Writer, estimate


def test_product_budget_and_headroom():
    rates = {"A": (3, 4), "B": (1.1, 8)}
    budget = estimate(1, rates, 31)
    assert budget["product_bytes"] == {"A": 12, "B": 16}
    assert budget["required"] == 31 and budget["remaining"] == 0
    assert budget["enough"] and budget["warning"] is None
    limited = estimate(1, {"B": rates["B"]}, 17)
    assert not limited["enough"] and limited["remaining"] == -1
    assert "large bande" in limited["warning"] and "insuffisant" in limited["warning"]
    for bad in ({"A": (0, 4)}, {"A": (np.nan, 8)}, {"B": (2, 1.5)}, {}):
        with pytest.raises(ValueError):
            estimate(1, bad, 20)


@pytest.fixture
def capture(tmp_path):
    signal = Frame(np.tile([.25, -.25j, -.25, .25j], 10), 0, 20, center=150e6)
    with Writer(tmp_path, {"provenance": "simulation"}, rotate_bytes=20*8) as w:
        w.write(signal)
        w.event(12, "annotation", note="témoin")
        w.write(replace(signal, iq=signal.iq[::2], fs=10, stream="B"), "B", 2)
    reader = Reader(tmp_path)
    reader.save_analysis({"product": "A"}, {"power_FS": .0625})
    return reader, signal


def test_availability_after_removal_and_catalog(tmp_path, capture):
    reader, signal = capture
    assert reader.availability(11, 34) == (True, "")
    assert reader.availability(11, 34, "B") == (True, "")
    assert not reader.availability(11, 41)[0]
    assert not reader.availability(0, 1, segment="S2")[0]
    assert not reader.availability(1, 1)[0]
    (tmp_path / reader.parts[0]["file"]).unlink()
    ok, reason = reader.availability(11, 34)
    assert not ok and "supprimés" in reason
    with pytest.raises(ValueError, match="supprimés"):
        reader.extract(11, 34)
    assert reader.availability(20, 40) == (True, "")
    np.testing.assert_array_equal(reader.extract(20, 40), signal.iq[20:])
    np.testing.assert_array_equal(reader.extract(11, 34, "B"), signal.iq[12:34:2])
    catalog = Catalog(tmp_path / "session.json")
    assert catalog.context["provenance"] == "simulation"
    assert [r["note"] for r in catalog.events if r["type"] == "annotation"] == ["témoin"]
    assert catalog.results()[0]["power_FS"] == .0625
    with pytest.raises((OSError, ValueError)):
        Reader(tmp_path)


@pytest.mark.parametrize("field", ["file", "metadata"])
def test_availability_after_change(tmp_path, capture, field):
    reader, _ = capture
    with (tmp_path / reader.parts[0][field]).open("ab") as stream:
        stream.write(b"X")
    ok, reason = reader.availability(0, 4)
    assert not ok and "modifiée" in reason
    with pytest.raises(ValueError, match="modifiée"):
        next(reader.frames())


def test_independent_riff_stream(tmp_path):
    p = tmp_path / "baseband_2000000Hz_example.wav"
    iq = np.arange(-100, 100, dtype="<i2").reshape(-1, 2)
    with wave.open(str(p), "wb") as file:
        file.setparams((2, 2, 8000, 100, "NONE", "NONE"))
        file.writeframes(iq.tobytes())
    blocks = list(formats.iter_wav(p, block=17, start=23, stop=87))
    assert [(b.first, b.count) for b in blocks] == [(23, 17), (40, 17), (57, 17), (74, 13)]
    assert all(b.meta["missing"] == ["utc"] and b.meta["wav"]["pairs"] == "100"
               and b.fs == 8000 and b.center == 2e6 for b in blocks)
    np.testing.assert_array_equal(np.concatenate([b.iq for b in blocks]),
                                  (iq[23:87, 0] + 1j*iq[23:87, 1])/32768)
    for kwargs in ({"start": -1}, {"stop": 101}, {"start": 10, "stop": 10}, {"block": 0}):
        with pytest.raises(ValueError):
            next(formats.iter_wav(p, **kwargs))
    other = p.rename(tmp_path / "unknown.wav")
    with pytest.raises(ValueError, match="inconnue"):
        next(formats.iter_wav(other))
    frame = next(formats.iter_wav(other, "SDR++"))
    assert frame.meta["missing"] == ["center", "utc"]
    data = other.read_bytes()
    other.write_bytes(data[:-1])
    with pytest.raises(ValueError, match="tronqué"):
        next(formats.iter_wav(other, "SDR++"))
    # Odd-sized ancillary chunk with its required alignment byte.
    chunk = struct.pack("<4sI4s", b"PEAK", 3, b"abc")
    other.write_bytes(b"RIFF" + struct.pack("<I", len(data)+len(chunk)-8)
                      + data[8:36] + chunk + data[36:])
    assert next(formats.iter_wav(other, "SDR++")).count == 100
    other.write_bytes(other.read_bytes().replace(b"PEAK", b"xxxx"))
    with pytest.raises(ValueError, match="non pris en charge"):
        next(formats.iter_wav(other, "SDR++"))


def test_raw_declaration_missing_fields_and_utc(tmp_path):
    p = tmp_path / "complex.raw"
    p.write_bytes(struct.pack(">ffff", -.5, .25, -.25, .5))
    args = dict(order="QI", endian="big", fmt="CF32", fs=2e6)
    plain = formats.read_raw(p, **args)
    assert plain.meta["missing"] == ["center", "utc"]
    np.testing.assert_array_equal(plain.iq, [.25-.5j, .5-.25j])
    with pytest.raises(ValueError, match="fuseau"):
        formats.read_raw(p, **args, utc="2026-02-01T04:05:06")
    raw = formats.read_raw(p, **args, utc="2026-02-01T04:05:06.999999750Z", center=2e6)
    assert not raw.meta["missing"] and raw.meta["time"]["time_domain"] == "file_utc"
    out = formats.write_sigmf(tmp_path / "sample", raw.slice(1, 2))
    copied = formats.read_sigmf(out)
    assert copied.meta["time"]["utc"] == "2026-02-01T04:05:07.00000025Z"
    assert copied.iq[0] == raw.iq[1]
    with Writer(tmp_path / "session", {}, rotate_bytes=8) as writer:
        writer.write(raw)
    reader = Reader(tmp_path / "session")
    meta = reader.path / reader.parts[1]["metadata"]
    assert formats.read_sigmf(meta).meta["time"]["utc"] == copied.meta["time"]["utc"]


def test_sigmf_annotations_capture_boundary_and_offset(tmp_path):
    data = tmp_path / "foreign.sigmf-data"
    np.arange(60, dtype="<i2").tofile(data)
    doc = {"global": {"core:version": "1.2.6", "core:sample_rate": 40,
                      "core:datatype": "ci16_le"},
           "captures": [{"core:sample_start": 0},
                        {"core:sample_start": 10, "core:frequency": 120,
                         "core:datetime": "2026-01-02T03:04:05Z"}],
           "annotations": [{"core:sample_start": 9, "core:sample_count": 8, "core:label": "a"},
                           {"core:sample_start": 15, "core:label": "b"},
                           {"core:sample_start": 17, "core:sample_count": 5, "core:label": "c"},
                           {"core:sample_start": 20, "core:label": "d"}]}
    meta = data.with_suffix(".sigmf-meta")
    meta.write_text(json.dumps(doc), encoding="utf-8")
    a, b = formats.iter_sigmf(data)
    assert a.meta["missing"] == ["center", "utc"]
    assert not b.meta["missing"] and b.first == 10 and b.meta["time"]["sample_anchor"] == "10"
    out = formats.write_sigmf(tmp_path / "out", b.slice(13, 20))
    selected = formats.read_sigmf(out)
    assert selected.meta["time"]["utc"] == "2026-01-02T03:04:05.075Z"
    assert selected.meta["sigmf"]["annotations"] == [
        {"core:sample_start": 0, "core:sample_count": 4, "core:label": "a"},
        {"core:sample_start": 2, "core:label": "b"},
        {"core:sample_start": 4, "core:sample_count": 3, "core:label": "c"}]
    assert b.meta["sigmf"] == doc
    doc["annotations"].reverse()
    meta.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="ordonnée"):
        next(formats.iter_sigmf(data))
