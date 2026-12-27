"""Legacy ATA metadata profile. Synthetic bytes only, no observation files or network."""
import hashlib
from io import BytesIO, StringIO
import json
from pathlib import Path
import struct
from types import SimpleNamespace

import numpy as np
import pytest

from deepspace import formats


NAME = "Voyager-1_2020-11-14T18-48-23.992418_1x.sigmf-meta"
STAMP = "2020-11-14T18:48:36.372171"


@pytest.fixture
def pair(monkeypatch):
    iq = struct.pack("<10h", -32768, 0, 0, 16384, -8192, 0, 0, -8192, 32767, 0)
    # Layout of the public record 4521217. This short synthetic vector has its own hash.
    doc = {"global": {"core:author": "Daniel Estévez", "core:version": "0.0.2",
                      "core:description": "Recording of Voyager-1 X-band signal done at Allen "
                                          "Telescope Array on 2020-11-14; this file corresponds "
                                          "to scan 1/4, antenna 4g and polarization X",
                      "core:hw": "ATA antenna 4g, polarization X, LO d, USRP N32x",
                      "core:datatype": "ci16_le", "core:sample_rate": 960000,
                      "core:sha512": hashlib.sha512(iq).hexdigest()},
           "captures": [{"core:datetime": STAMP, "core:frequency": 8419700000,
                         "core:sample_start": 0}],
           "annotations": []}
    meta = Path(NAME)
    data = meta.with_suffix(".sigmf-data")
    original_open, original_stat = Path.open, Path.stat

    def open_file(path, mode="r", *args, **kwargs):
        if path == meta:
            assert mode == "r"
            return StringIO(json.dumps(doc))
        if path == data:
            assert mode == "rb"
            return BytesIO(iq)
        return original_open(path,mode,*args,**kwargs)

    def stat_file(path,*args,**kwargs):
        if path == data:
            return SimpleNamespace(st_size=len(iq))
        return original_stat(path,*args,**kwargs)

    monkeypatch.setattr(Path,"open",open_file)
    monkeypatch.setattr(Path,"stat",stat_file)
    return doc


def test_ata_naive_timestamp_and_windows_stem(pair):
    assert formats.inspect_sigmf(NAME) == pair
    blocks = list(formats.iter_sigmf(Path(NAME).with_suffix(".sigmf-data"), block=2))
    assert [(b.first,b.end) for b in blocks] == [(0,2),(2,4),(4,5)]
    np.testing.assert_array_equal(np.concatenate([b.iq for b in blocks]),
                                  [-1, .5j, -.25, -.25j, 32767/32768])
    for b in blocks:
        assert b.fs == 960000 and b.center == 8419700000
        assert b.meta["sigmf"] == pair
        assert b.meta["ata"] == {"scan":1,"antenna":"4g","polarization":"X"}
        assert b.meta["polarization"] == "X"
        clock = b.meta["time"]
        assert clock["recorded_datetime"] == STAMP
        assert clock["utc"] is None and clock["time_domain"] == "relative_file"
        assert b.meta["missing"] == ["utc"] and "sans fuseau" in clock["warning"]
        assert formats.utc_at(clock,b.first,b.fs) is None


def test_ata_other_polarization_explicit_zone_no_checksum(pair):
    g = pair["global"]
    del g["core:sha512"]
    for key in ("core:description","core:hw"):
        g[key] = g[key].replace("1/4","4/4").replace("polarization X","polarization Y")
    pair["captures"][0]["core:datetime"] += "Z"
    first = next(formats.iter_sigmf(NAME,block=1))
    assert first.meta["ata"]["scan"] == 4 and first.meta["polarization"] == "Y"
    assert first.meta["time"]["utc"] == STAMP+"Z"
    assert first.meta["time"]["time_domain"] == "file_utc" and first.meta["missing"] == []


@pytest.mark.parametrize("kind",["sha512","format","rate","unknown","center","hardware","date",
                                  "origin","many","offset","annotations","version","modern_naive"])
def test_reject_other_profiles_before_yield(pair,kind):
    g,cap = pair["global"],pair["captures"][0]
    match kind:
        case "sha512": g["core:sha512"] = "0"*128
        case "format": g["core:datatype"] = "cf32_le"
        case "rate": g["core:sample_rate"] = 48000
        case "unknown": g["core:description"] = "another observation"
        case "center": cap["core:frequency"] = 100000000
        case "hardware": g["core:hw"] = "ATA antenna 4g, polarization Y, LO d"
        case "date": cap["core:datetime"] = "2020-11-14T25:00:00"
        case "origin": cap["core:sample_start"] = 1
        case "many": pair["captures"].append(dict(cap, **{"core:sample_start":2}))
        case "offset": g["core:offset"] = 8
        case "annotations": pair["annotations"].append({"core:sample_start":1})
        case "version": g["core:version"] = "0.0.3"
        case "modern_naive": g["core:version"] = "1.2.6"
    with pytest.raises(ValueError,match="SHA-512" if kind=="sha512" else None):
        next(formats.iter_sigmf(NAME,block=1))


def test_legacy_not_a_native_session_part(pair):
    with pytest.raises(ValueError,match="session"):
        formats.inspect_sigmf(NAME,metadata=NAME,sha256="0"*64)
