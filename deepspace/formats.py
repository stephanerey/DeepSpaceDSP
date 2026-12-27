"""Single-channel IQ formats. All public sample arrays contain normalised I+jQ."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import struct
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import numpy as np

from .model import Frame


WIDTH = {"cf32_le": 8, "ci16_le": 4}


def encode(iq, fmt):
    x = np.ascontiguousarray(iq, dtype="<c8").view("<f4")
    if not np.isfinite(x).all():
        raise ValueError("Échantillon non fini")
    if fmt == "cf32_le":
        return memoryview(x).cast("B")
    if fmt != "ci16_le":
        raise ValueError("Format IQ non géré")
    quantised = np.rint(x * 32768)
    if np.any((quantised < -32768) | (quantised > 32767)):
        raise ValueError("Dépassement CS16, utiliser CF32 pour conserver les IQ")
    return memoryview(quantised.astype("<i2")).cast("B")


def decode(data, fmt, *, order="IQ", endian="little"):
    if (fmt not in WIDTH or not len(data) or len(data) % WIDTH[fmt]
            or order not in ("IQ", "QI") or endian not in ("little", "big")):
        raise ValueError("Déclaration IQ invalide ou paire tronquée")
    byte = "<" if endian == "little" else ">"
    if fmt == "cf32_le":
        x = np.frombuffer(data, byte + "c8").astype(np.complex64, copy=False)
    else:
        x = (np.frombuffer(data, byte + "i2").astype(np.float32) / 32768).view(np.complex64)
    if not np.isfinite(x).all():
        raise ValueError("IQ non finis")
    return x if order == "IQ" else x.imag + 1j*x.real


def read_raw(path, *, fmt, order, endian, fs, center=None, utc=None):
    """Import a declared excerpt. No inference from path or file size."""
    if fmt not in ("CF32", "CS16"):
        raise ValueError("Déclarer CF32 ou CS16")
    data = decode(Path(path).read_bytes(), "cf32_le" if fmt == "CF32" else "ci16_le",
                  order=order, endian=endian)
    declaration = dict(format=fmt, order=order, endian=endian, fs=fs, center=center, utc=utc)
    if utc is not None:
        _parse_utc(utc)
    clock = dict(utc=utc, sample_anchor="0", method="declaration",
                 time_domain="file_utc" if utc else "relative_file")
    missing = [k for k in ("center", "utc") if declaration[k] is None]
    return Frame(data, 0, fs, center, source="raw",
                 meta=dict(format=fmt, declaration=declaration, time=clock, missing=missing))


def sig_metadata(fmt, fs, center, sha512, utc=None, annotations=None):
    capture = {"core:sample_start": 0}
    if center is not None:
        capture["core:frequency"] = center
    if utc is not None:
        capture["core:datetime"] = utc
    return {"global": {"core:version": "1.2.6", "core:datatype": fmt,
                       "core:num_channels": 1, "core:sample_rate": fs,
                       "core:sha512": sha512},
            "captures": [capture], "annotations": annotations or []}


def file_hashes(path):
    short, long = hashlib.sha256(), hashlib.sha512()
    with Path(path).open("rb") as stream:
        while data := stream.read(1024*1024):
            short.update(data)
            long.update(data)
    return short.hexdigest(), long.hexdigest()


def _ata_profile(record):
    """Recognise only the Voyager-1 ATA 2020 recording layout, not generic SigMF 0.0.2."""
    g = record["global"]
    captures = record["captures"]
    description = re.fullmatch(
        r"Recording of Voyager-1 X-band signal done at Allen Telescope Array on 2020-11-14"
        r".*?scan\s+([1-4])/4, antenna ([a-z0-9]+) and polarization ([XY])",
        g.get("core:description", ""), re.IGNORECASE)
    if (not description or not str(g.get("core:author", "")).startswith("Daniel Estévez")
            or g["core:datatype"] != "ci16_le" or g["core:sample_rate"] != 960000
            or len(captures) != 1 or record["annotations"] != []):
        raise ValueError("Profil SigMF 0.0.2 limité à Voyager-1 ATA 2020")
    scan, antenna, pol = description.groups()
    capture = captures[0]
    stamp = capture["core:datetime"]
    if (not str(g.get("core:hw", "")).casefold().startswith(
            f"ATA antenna {antenna}, polarization {pol},".casefold())
            or capture["core:frequency"] != 8419700000
            or not re.fullmatch(r"2020-11-14T\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+]00:00)?", stamp)):
        raise ValueError("Configuration ou date Voyager-1 ATA incohérente")
    # Validate the calendar even when the recording header lacks a time zone.
    datetime.fromisoformat(stamp)
    return dict(scan=int(scan), antenna=antenna, polarization=pol.upper())


def inspect_sigmf(path, metadata=None, sha256=None):
    """Validate metadata and the IQ payload before delivering a single pair."""
    data = Path(path).with_suffix(".sigmf-data")
    file = Path(metadata) if metadata else data.with_suffix(".sigmf-meta")
    record = json.loads(file.read_text(encoding="utf-8"))
    try:
        g = record["global"]
        fmt, fs = g["core:datatype"], g["core:sample_rate"]
        legacy = g["core:version"] == "0.0.2"
        if legacy:
            # Native session parts always use the current profile.
            if metadata is not None and sha256 is not None:
                raise ValueError("Partie de session SigMF 1.2.6 requise")
            _ata_profile(record)
        if (not legacy and g["core:version"] != "1.2.6" or fmt not in WIDTH
                or g.get("core:num_channels", 1) != 1 or g.get("core:offset", 0) != 0
                or g.get("core:trailing_bytes", 0) or g.get("core:dataset")
                or type(fs) not in (int, float) or not math.isfinite(fs) or fs <= 0):
            raise ValueError("Profil SigMF 1.2.6 mono-voie requis")
        count, tail = divmod(data.stat().st_size, WIDTH[fmt])
        captures = record["captures"]
        if not count or tail or not captures or captures[0]["core:sample_start"] != 0:
            raise ValueError("Taille ou origine SigMF incorrecte")
        previous = -1
        for c in captures:
            first = c["core:sample_start"]
            if (type(first) is not int or not previous < first < count
                    or c.get("core:header_bytes", 0)
                    or not math.isfinite(c.get("core:frequency", 0))):
                raise ValueError("Capture SigMF incohérente")
            if not legacy and "core:datetime" in c:
                _parse_utc(c["core:datetime"])
            previous = first
        previous = -1
        for a in record["annotations"]:
            start, n = a["core:sample_start"], a.get("core:sample_count", 0)
            if (type(start) is not int or type(n) is not int or n < 0
                    or not 0 <= start < count or start + n > count or start < previous):
                raise ValueError("Annotation hors capture ou mal ordonnée")
            previous = start
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("Métadonnées SigMF incomplètes") from exc
    if legacy and sha256 is None and "core:sha512" in g:
        # Large ATA files need just the advertised digest and bounded reads.
        with data.open("rb") as stream:
            if hashlib.file_digest(stream, "sha512").hexdigest() != g["core:sha512"]:
                raise ValueError("SHA-512 SigMF incorrect")
    elif sha256 is not None or "core:sha512" in g:
        h256, h512 = file_hashes(data)
        if sha256 is not None and h256 != sha256:
            raise ValueError("SHA-256 de la partie incorrect")
        if g.get("core:sha512", h512) != h512:
            raise ValueError("SHA-512 SigMF incorrect")
    return record


def iter_sigmf(path, block=65536):
    if type(block) is not int or block <= 0:
        raise ValueError("Taille de bloc SigMF invalide")
    record = inspect_sigmf(path)
    g = record["global"]
    fmt, fs = g["core:datatype"], g["core:sample_rate"]
    data = Path(path).with_suffix(".sigmf-data")
    starts = [c["core:sample_start"] for c in record["captures"]]
    starts.append(data.stat().st_size // WIDTH[fmt])
    with data.open("rb") as stream:
        for i, cap in enumerate(record["captures"]):
            first, end = starts[i:i+2]
            stamp = cap.get("core:datetime")
            ata = _ata_profile(record) if g["core:version"] == "0.0.2" else None
            if ata and datetime.fromisoformat(stamp).tzinfo is None:
                stamp = None
            meta = dict(sigmf=record, format="CS16" if fmt == "ci16_le" else "CF32",
                        time={"utc": stamp, "sample_anchor": str(first),
                              "time_domain": "file_utc" if stamp else "relative_file"},
                        missing=[k for k, v in (("center", cap.get("core:frequency")),
                                                ("utc", stamp)) if v is None])
            if ata:
                meta.update(ata=ata, polarization=ata["polarization"])
                meta["time"]["recorded_datetime"] = cap["core:datetime"]
                if not stamp:
                    meta["time"]["warning"] = "SigMF 0.0.2 sans fuseau, UTC non qualifiée"
            for pos in range(first, end, block):
                n = min(block, end-pos)
                iq = decode(stream.read(n*WIDTH[fmt]), fmt)
                if len(iq) != n:
                    raise ValueError("Capture tronquée")
                yield Frame(iq, pos, fs, cap.get("core:frequency"), source="SigMF",
                            segment=f"S{i+1}", meta=meta)


def read_sigmf(path):
    parts = iter_sigmf(path, block=2**63)
    frame = next(parts)
    if next(parts, None) is not None:
        raise ValueError("Plusieurs captures, utiliser iter_sigmf")
    return frame


def _parse_utc(stamp):
    if not isinstance(stamp, str):
        raise ValueError("Date UTC ISO 8601 requise")
    base = datetime.fromisoformat(stamp)
    if base.tzinfo is None:
        raise ValueError("Date UTC sans fuseau")
    return base


def utc_at(clock, first, source_rate, *, min_digits=1):
    """Shift an explicitly declared UTC anchor, preserving sub-microsecond precision."""
    stamp = clock.get("utc")
    if clock.get("time_domain") not in ("utc_qualified", "file_utc") or not stamp:
        return None
    base = _parse_utc(stamp)
    anchor = int(clock.get("sample_anchor", first))
    elapsed = Fraction(first-anchor) / Fraction(str(source_rate))
    # datetime has only microsecond precision, retain any finer fractional digits.
    digits = re.search(r"[.,](\d+)", stamp)
    fraction = Decimal("0." + digits.group(1)) if digits else Decimal(0)
    fraction += Decimal(elapsed.numerator)/Decimal(elapsed.denominator)
    fraction = round(fraction, 15)
    seconds = math.floor(fraction)
    instant = base.astimezone(timezone.utc).replace(microsecond=0) + timedelta(seconds=seconds)
    digits = format(fraction-seconds, ".15f")[2:].rstrip("0").ljust(min_digits, "0")
    return instant.strftime("%Y-%m-%dT%H:%M:%S.") + digits + "Z"


def _capture_time(frame):
    return utc_at(frame.meta.get("time") or {}, frame.first, frame.rate * frame.meta.get("stride", 1))


def _clip_annotations(frame):
    """Translate a source annotation to excerpt indices, retaining even a partial span."""
    original = frame.meta.get("sigmf", {}).get("annotations", ())
    result = []
    for annotation in original:
        a = annotation["core:sample_start"]
        if "core:sample_count" not in annotation:
            if frame.first <= a < frame.end:
                result.append({**annotation, "core:sample_start": a-frame.first})
            continue
        b = a + annotation["core:sample_count"]
        if b > frame.first and a < frame.end:
            first = max(a, frame.first)
            result.append({**annotation, "core:sample_start": first-frame.first,
                           "core:sample_count": min(b,frame.end)-first})
    return result


def write_sigmf(path, frame, fmt="cf32_le", annotations=None):
    data = Path(path).with_suffix(".sigmf-data")
    meta = data.with_suffix(".sigmf-meta")
    if meta.exists():
        raise FileExistsError(meta)
    raw = encode(frame.iq, fmt)
    if annotations is None:
        annotations = _clip_annotations(frame)
    previous = -1
    for annotation in annotations:
        first = annotation.get("core:sample_start")
        count = annotation.get("core:sample_count", 0)
        if (type(first) is not int or type(count) is not int or not 0 <= first < frame.count
                or count < 0 or first+count > frame.count or first < previous):
            raise ValueError("Annotation hors extrait SigMF ou mal ordonnée")
        previous = first
    record = sig_metadata(fmt, frame.fs, frame.center, hashlib.sha512(raw).hexdigest(),
                          _capture_time(frame), annotations)
    with data.open("xb") as stream:
        stream.write(raw)
    with meta.open("x", encoding="utf-8") as stream:
        json.dump(record, stream, allow_nan=False)
    return meta


def _systemtime(date):
    if date is None:
        return bytes(16)
    return struct.pack("<8H", date.year, date.month, date.isoweekday() % 7, date.day,
                       date.hour, date.minute, date.second, date.microsecond // 1000)


def _aux_date(raw):
    if not any(raw):
        return None
    y, m, _, d, h, minute, s, ms = struct.unpack("<8H", raw)
    # A SYSTEMTIME has no timezone indication. Never treat it as qualified UTC.
    return datetime(y, m, d, h, minute, s, ms*1000).isoformat()


def write_wav(path, frame, variant="HDSDR", fmt="ci16_le", *, limit=2**31 - 1):
    """Return all RIFF paths. SDR++ stores the center in the file name."""
    file = Path(path)
    if (variant not in ("HDSDR", "SDR++") or fmt not in WIDTH
            or int(frame.fs) != frame.fs or frame.fs * WIDTH[fmt] >= 2**32):
        raise ValueError("Variante, débit ou profondeur WAV non pris en charge")
    center = frame.center
    if center is not None and (center < 0 or int(center) != center):
        raise ValueError("WAV exige un centre entier positif ou nul")
    if variant == "HDSDR" and (center is None or center >= 2**32):
        raise ValueError("Centre HDSDR requis sur 32 bits")
    if variant == "SDR++":
        hz = re.findall(r"[0-9]+Hz", file.name)
        if hz and (len(hz) > 1 or int(hz[0][:-2]) != center):
            raise ValueError("Centre incompatible avec le nom SDR++")
        if not hz and center is not None:
            file = file.with_name(f"baseband_{int(center)}Hz_{file.name}")
    width, fs = WIDTH[fmt], int(frame.fs)
    capacity = (min(limit, 2**32 - 1) - (216 if variant == "HDSDR" else 44)) // width
    if capacity < 1:
        raise ValueError("Limite RIFF insuffisante")
    results = []
    stamp = _capture_time(frame)
    t0 = datetime.fromisoformat(stamp) if stamp else None
    for i, start in enumerate(range(0, frame.count, capacity)):
        stop = min(frame.count, start + capacity)
        target = file if not i else file.with_stem(f"{file.stem}_{i+1:04d}")
        aux = b""
        if variant == "HDSDR":
            aux = (struct.pack("<4sI", b"auxi", 164)
                   + _systemtime(t0 and t0 + timedelta(seconds=start/fs))
                   + _systemtime(t0 and t0 + timedelta(seconds=stop/fs))
                   + struct.pack("<I128x", int(center)))
        data = encode(frame.iq[start:stop], fmt)
        header = struct.pack("<4sI4s4sIHHIIHH", b"RIFF", 36+len(aux)+len(data),
                             b"WAVE", b"fmt ", 16, 1 if width == 4 else 3,
                             2, fs, fs*width, width, width*4)
        with target.open("xb") as out:
            out.write(header + aux + struct.pack("<4sI", b"data", len(data)))
            out.write(data)
        results.append(target)
    return results


def iter_wav(path, variant=None, block=65536, *, start=0, stop=None):
    """Yield the requested half-open IQ interval without materialising a long RIFF file."""
    if type(block) is not int or block < 1:
        raise ValueError("Taille de bloc WAV invalide")
    file = Path(path)
    with file.open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        header = stream.read(12)
        if (size < 44 or header[:4] != b"RIFF" or header[8:] != b"WAVE"
                or int.from_bytes(header[4:8], "little") + 8 != size):
            if size > 2**32+7 and header[:4] == b"RIFF":
                raise ValueError("Taille RIFF 32 bits dépassée, fichier WAV à scinder à la source")
            raise ValueError("WAV RIFF tronqué ou inconnu")
        chunks = {}
        while stream.tell() < size:
            raw = stream.read(8)
            key, n = raw[:4], int.from_bytes(raw[4:], "little")
            if len(raw) != 8 or key in chunks or stream.tell() + n + n%2 > size:
                raise ValueError("Bloc WAV incohérent")
            if (key == b"auxi" and n != 164 or key == b"fmt " and n not in (16, 18)
                    or key not in (b"data", b"auxi", b"fmt ", b"LIST", b"fact", b"JUNK", b"PEAK")):
                raise ValueError("Bloc WAV non pris en charge")
            chunks[key] = (stream.tell(), n)
            stream.seek(n + n%2, 1)
        if b"fmt " not in chunks or b"data" not in chunks:
            raise ValueError("Format ou données WAV absents")
        stream.seek(chunks[b"fmt "][0])
        code, channels, fs, bps, width, depth = struct.unpack("<HHIIHH", stream.read(16))
        if (channels != 2 or fs == 0 or bps != fs*width or depth != width*4
                or (code, depth) not in ((1, 16), (3, 32))):
            raise ValueError("IQ stéréo PCM16 ou float32 requis")
        fmt = "ci16_le" if code == 1 else "cf32_le"
        center, details = None, {}
        if b"auxi" in chunks:
            kind = "HDSDR"
            stream.seek(chunks[b"auxi"][0])
            aux = stream.read(164)
            center = int.from_bytes(aux[32:36], "little")
            details.update(start=_aux_date(aux[:16]), stop=_aux_date(aux[16:32]),
                           auxi_hex=aux.hex())
        elif file.name.lower().startswith("baseband_") or variant == "SDR++":
            kind = "SDR++"
            hz = re.findall(r"[0-9]+Hz", file.name)
            if len(hz) > 1:
                raise ValueError("Plusieurs centres SDR++ possibles")
            if hz:
                center = int(hz[0][:-2])
        else:
            raise ValueError("Variante WAV inconnue, déclarer SDR++ si confirmé")
        if variant is not None and kind != variant:
            raise ValueError("Variante WAV contradictoire")
        pos, n = chunks[b"data"]
        pairs, tail = divmod(n, width)
        if not pairs or tail:
            raise ValueError("WAV sans paire complète ou tronqué")
        stop = pairs if stop is None else stop
        if type(start) is not int or type(stop) is not int or not 0 <= start < stop <= pairs:
            raise ValueError("Bornes de lecture WAV invalides")
        stream.seek(pos+start*width)
        details.update(pairs=str(pairs), bits=depth, code=code, order="IQ")
        for first in range(start, stop, block):
            count = min(stop-first, block)
            raw = stream.read(count*width)
            if len(raw) != count*width:
                raise ValueError("WAV tronqué pendant la lecture")
            yield Frame(decode(raw, fmt), first, fs, center, source=kind,
                        meta={"time": {"utc": None, "time_domain": "relative_file"},
                              "format": "CS16" if fmt == "ci16_le" else "CF32",
                              "wav": details, "filename": file.name,
                              "missing": ["utc"] if center is not None else ["center", "utc"]})


def read_wav(path, variant=None):
    """Convenience for short complete files. Use iter_wav for longer observations."""
    return next(iter_wav(path, variant, block=2**32))
