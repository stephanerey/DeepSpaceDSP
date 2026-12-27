"""Versioned session storage. Source ranges are half-open in complex input pairs."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import re
import time
import uuid
from bisect import bisect_right
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO

import numpy as np

from . import formats
from .model import Frame, index


@dataclass(frozen=True)
class Range:
    """Stride is the number of source pairs between product centers."""
    start: int
    stop: int
    stride: int = 1

    def __post_init__(self):
        if (any(type(x) is not int for x in (self.start, self.stop, self.stride))
                or self.stride < 1 or self.start < 0 or self.stop <= self.start
                or (self.stop - self.start) % self.stride):
            raise ValueError("Plage source invalide")

    @property
    def count(self):
        return (self.stop - self.start) // self.stride

    def as_json(self):
        return dict(source_start=str(self.start), source_end_exclusive=str(self.stop),
                    stride=self.stride)

    @classmethod
    def parse(cls, record):
        return cls(index(record["source_start"]), index(record["source_end_exclusive"]),
                   record.get("stride", 1))


@dataclass
class ActivePart:
    product: str
    stride: int
    stream: BinaryIO
    header: dict
    start: int
    limit: int
    fmt: str
    sha256: object
    sha512: object
    count: int = 0


def version(record, schema, session_id=None):
    if (not isinstance(record, dict)
            or not re.fullmatch(schema + r"/1\.[0-9]+", record.get("schema", ""))
            or not record.get("session_id")
            or session_id is not None and record["session_id"] != session_id):
        raise ValueError(f"{schema} incompatible ou session incorrecte")


def estimate(seconds, rates, free):
    """rates maps product names to (complex samples/s, bytes/pair). Excludes metadata."""
    bps = {k: fs * width for k, (fs, width) in rates.items()}
    if (not bps or seconds <= 0 or free < 0 or not math.isfinite(seconds)
            or not math.isfinite(free) or any(not math.isfinite(fs) or fs <= 0
            or type(width) is not int or width <= 0 for fs, width in rates.values())):
        raise ValueError("Durée, volume ou débit invalide")
    total = sum(bps.values())
    products = {k: math.ceil(fs*seconds)*width for k,(fs,width) in rates.items()}
    size = sum(products.values())
    with_margin = (11 * size + 9) // 10
    warnings = []
    if "A" not in rates:
        warnings.append("Sans A, réanalyse large bande impossible")
    if free < with_margin:
        warnings.append("Espace disque insuffisant pour la durée et la marge demandées")
    return dict(products_bps=bps, product_bytes=products, bytes_per_s=total, bytes=size,
                required=with_margin, remaining=free-with_margin, available_s=free / total / 1.1,
                enough=free >= with_margin, warning=" · ".join(warnings) or None)


def _json(value):
    def convert(item):
        if isinstance(item, np.generic):
            return item.item()
        if isinstance(item, np.ndarray):
            return item.tolist()
        raise TypeError(f"Paramètre non sérialisable {type(item)}")
    return json.dumps(value, ensure_ascii=False, allow_nan=False, default=convert)


def _sync(stream):
    stream.flush()
    os.fsync(stream.fileno())


def publish(path, record):
    """Replace only the small index after synchronizing its complete new version."""
    path = Path(path)
    temp = path.with_suffix("." + uuid.uuid4().hex + ".tmp")
    with temp.open("x", encoding="utf-8") as file:
        file.write(_json(record))
        _sync(file)
    os.replace(temp, path)


def _append(path, record):
    with path.open("a", encoding="utf-8") as file:
        file.write(_json(record) + "\n")
        _sync(file)


def _path(root, name):
    rel = Path(name)
    if rel.anchor or ".." in rel.parts or not (root / rel).resolve().is_relative_to(root):
        raise ValueError(f"Chemin externe interdit {name}")
    return root / rel


def _load(path):
    return path.read_text(encoding="utf-8")


class Writer:
    """Single-consumer recorder. A rotation only closes a file, never a DSP window."""

    def __init__(self, path, context, rotate_bytes=2**30, *, rotate_s=None):
        self.path = Path(path).resolve()
        self.path.mkdir(parents=True, exist_ok=True)
        if any(self.path.iterdir()):
            raise FileExistsError("Choisir un nouveau répertoire de session")
        if type(rotate_bytes) is not int or rotate_bytes < 4 or (
                rotate_s is not None and (not math.isfinite(rotate_s) or rotate_s <= 0)):
            raise ValueError("Taille ou durée de rotation incorrecte")
        self.rotate_bytes, self.rotate_s = rotate_bytes, rotate_s
        self.context = deepcopy(context)
        self.session = context.get("session_id") or str(uuid.uuid4())
        self.context["session_id"] = self.session
        self.manifest = dict(schema="session/1.0", session_id=self.session, state="recording",
                             context=self.context, station=context.get("station"),
                             target=context.get("target"), rf=context.get("rf"),
                             provenance=context.get("provenance", "unknown"),
                             segments=[], software="DeepSpaceDSP/1.0",
                             events="events.jsonl", parts="parts.jsonl", analyses=[], results=[])
        self.active = {}
        self.sequence = defaultdict(int)
        self.cursor = defaultdict(int)
        self.last_durable = {}
        self.closed = False
        self.error = None
        self.previous = {}
        self.last_tracking = {}
        for file in ("events.jsonl", "parts.jsonl"):
            (self.path / file).touch(exist_ok=False)
        publish(self.path / "session.json", self.manifest)

    def event(self, sample: int, kind: str, **fields):
        if self.closed or type(sample) is not int or sample < 0 or not kind:
            raise ValueError("Événement invalide ou journal clos")
        event = dict(fields)
        event.update(schema="event/1.0", session_id=self.session, sample=str(sample), type=kind,
                     recorded_utc=datetime.now(timezone.utc).isoformat())
        try:
            _append(self.path / "events.jsonl", event)
        except OSError as exc:
            self.error = str(exc)
            self.abort()
            raise

    def _tracking(self, frame, product):
        """Keep the received pointing history even when several updates share a part."""
        meta = frame.meta
        state = (meta.get("quality") or {}).get("pointing")
        msg = meta.get("antrack") or {}
        if state is None and not msg and product not in self.last_tracking:
            return
        key = (frame.identity, msg.get("session_id"), msg.get("sequence"),
               {k: v for k, v in (state or {}).items() if k != "age_s"}, meta.get("target"))
        if self.last_tracking.get(product) == key:
            return
        self.last_tracking[product] = deepcopy(key)
        self.event(frame.first, "tracking_snapshot", product=product, segment_id=frame.segment,
                   epoch=str(frame.epoch), state=state,
                   snapshot={k: meta.get(k) for k in ("antrack", "target", "doppler_table")})

    def _open(self, frame, product, stride, first, fmt):
        self.sequence[product] += 1
        stem = f"{product}-{self.sequence[product]:05d}"
        header = frame.describe()
        header.update(session_id=self.session, upstream_session=frame.session,
                      first_sample=str(first), origin=str(frame.origin),
                      extra=deepcopy(frame.meta), format="CF32" if fmt == "cf32_le" else "CS16")
        if first != frame.first:
            header["extra"].pop("discontinuity", None)
        if "sequence" in header["extra"]:
            header["extra"]["sequence"] = str(header["extra"]["sequence"])
        limit = self.rotate_bytes // formats.WIDTH[fmt]
        if self.rotate_s is not None:
            limit = min(limit, int(self.rotate_s * frame.fs))
        if not limit:
            raise ValueError("Rotation inférieure à une paire")
        stream = (self.path / (stem + ".sigmf-data")).open("xb")
        self.active[product] = ActivePart(product, stride, stream, header, first, limit, fmt,
                                          hashlib.sha256(), hashlib.sha512())

    def _seal(self, product):
        part = self.active.pop(product)
        with part.stream as stream:
            _sync(stream)
        if not part.count:
            raise ValueError("Partie vide")
        file = Path(stream.name)
        metadata = file.with_suffix(".sigmf-meta")
        h = part.header
        h["count"] = part.count
        fs = h["fs_num"]/h["fs_den"]
        source = Range(part.start, part.start + part.stride*part.count, part.stride)
        when = h["time"]
        t = (part.start-index(h["origin"])) / (fs*part.stride)
        utc = formats.utc_at(when, part.start, fs*part.stride, min_digits=6)
        sig = formats.sig_metadata(part.fmt, fs, h["center_hz_effective"],
                                   part.sha512.hexdigest(), utc)
        publish(metadata, sig)
        info = dict(schema="part/1.0", session_id=self.session, segment_id=h["segment_id"],
                    **source.as_json(), product=product, part_id=file.stem, file=file.name,
                    metadata=metadata.name, format=part.fmt, first_product_sample=str(self.cursor[product]),
                    count=part.count, bytes=part.count*formats.WIDTH[part.fmt], time_start_s=t,
                    sha256=part.sha256.hexdigest(), status="closed", frame=h)
        _append(self.path / "parts.jsonl", info)
        self.cursor[product] += part.count
        self.last_durable[product] = source.stop - part.stride
        # The part journal remains authoritative after a crash. Coalesce only contiguous ranges.
        spans = self.manifest["segments"]
        tail = next((s for s in reversed(spans) if s["product"] == product), None)
        if (tail and tail["segment_id"] == h["segment_id"] and tail["epoch"] == h["epoch"]
                and tail["source_end_exclusive"] == str(source.start) and tail["stride"] == part.stride):
            tail["source_end_exclusive"] = str(source.stop)
        else:
            spans.append(dict(session_id=self.session, segment_id=h["segment_id"],
                              epoch=h["epoch"], product=product, **source.as_json()))

    def write(self, frame: Frame, product="A", stride=1):
        if self.closed or self.error:
            raise RuntimeError("Écriture suspendue ou close")
        if (not re.fullmatch(r"[a-zA-Z0-9_-]+", product) or type(stride) is not int
                or stride < 1 or product == "A" and stride != 1):
            raise ValueError("Produit ou décimation invalide")
        fmt = self.context.get("formats", {}).get(product, "cf32_le")
        if fmt not in formats.WIDTH:
            raise ValueError("Format SigMF inconnu")
        signature = (frame.identity, frame.fs, frame.origin, frame.center, frame.gain, stride,
                     frame.meta.get("rf_revision"), frame.meta.get("conversion_revision"),
                     frame.meta.get("law"))
        try:
            if product in self.previous:
                end, previous = self.previous[product]
                if end != frame.first or previous != signature or frame.meta.get("discontinuity"):
                    if product in self.active:
                        self._seal(product)
                    if signature[0] == previous[0] and frame.first < end:
                        raise ValueError("Recouvrement IQ non résolu")
                    kind = "boundary" if signature != previous else "gap"
                    self.event(frame.first, kind, product=product, expected=str(end),
                               segment_id=frame.segment, epoch=str(frame.epoch), gain_db=frame.gain,
                               center_hz=frame.center, fs=frame.fs)
            else:
                self.event(frame.first, "capture_started", product=product, segment_id=frame.segment)
            self._tracking(frame, product)
            done = 0
            while done < frame.count:
                if product not in self.active:
                    self._open(frame, product, stride, frame.first+stride*done, fmt)
                part = self.active[product]
                take = min(frame.count-done, part.limit-part.count)
                data = formats.encode(frame.iq[done:done+take], fmt)
                if part.stream.write(data) != len(data):
                    raise OSError("Écriture IQ partielle")
                part.sha256.update(data)
                part.sha512.update(data)
                part.count += take
                done += take
                if part.count == part.limit:
                    self._seal(product)
            self.previous[product] = (frame.first + frame.count*stride, signature)
        except Exception as exc:
            self.error = str(exc)
            self.abort()
            raise

    def abort(self):
        """Keep durable parts untouched. Unindexed data files are never replayed."""
        for part in self.active.values():
            try:
                part.stream.close()
            except OSError:
                pass
        self.active.clear()
        self.closed = True
        self.manifest.update(state="interrupted", error=self.error,
                             last_durable={p: str(i) for p, i in self.last_durable.items()})
        try:
            publish(self.path / "session.json", self.manifest)
        except OSError:
            pass  # The initial recording state already denotes an unclean shutdown.

    def close(self):
        if self.closed:
            return
        try:
            for product in list(self.active):
                self._seal(product)
            for product, (end, _) in self.previous.items():
                self.event(end, "capture_stopped", product=product)
            self.manifest["state"] = "closed"
            publish(self.path / "session.json", self.manifest)
            self.closed = True
        except Exception as exc:
            self.error = str(exc)
            self.abort()
            raise

    def __enter__(self):
        return self

    def __exit__(self, kind, exc, tb):
        if exc:
            self.abort()
        else:
            self.close()


class Catalog:
    """Read-only metadata, including archived annotations after the operator removes IQ."""

    def __init__(self, path):
        self.path = Path(path).resolve()
        if self.path.is_file() and self.path.name == "session.json":
            self.path = self.path.parent
        self.manifest = json.loads(_load(_path(self.path, "session.json")))
        version(self.manifest, "session")
        self.session = self.manifest["session_id"]
        self.context = self.manifest.get("context", self.manifest)
        self.events = []
        with _path(self.path, self.manifest["events"]).open(encoding="utf-8") as file:
            for line in file:
                record = json.loads(line)
                version(record, "event", self.session)
                index(record["sample"])
                self.events.append(record)
        self._results = []
        for name in self.manifest["results"]:
            row = json.loads(_load(_path(self.path, name)))
            version(row, "MeasurementResult", self.session)
            self._results.append(row)

    def results(self):
        return deepcopy(self._results)


class Reader:
    """Fail closed for changed parts. Recovery reads only complete published records."""

    def __init__(self, path, recover=False):
        self.path = Path(path).resolve()
        if self.path.is_file() and self.path.name == "session.json":
            self.path = self.path.parent
        self.manifest = json.loads(_load(_path(self.path, "session.json")))
        self.recover = recover
        self.warnings = []
        self._headers = {}
        self._signatures = {}
        try:
            self._validate()
        except (KeyError, TypeError, IndexError, ZeroDivisionError, AttributeError) as exc:
            raise ValueError(f"Manifeste incomplet ou valeur invalide {exc}") from exc

    def _records(self, key, schema):
        path = _path(self.path, self.manifest[key])
        with path.open("rb") as stream:
            for line in stream:
                if not line.endswith(b"\n") and self.recover and self.incomplete:
                    self.warnings.append(f"Queue incomplète ignorée dans {path.name}")
                    break
                record = json.loads(line)
                version(record, schema, self.session)
                yield record

    def _validate(self):
        m = self.manifest
        version(m, "session")
        self.session = m["session_id"]
        self.context = m.get("context", m)
        if self.session != self.context["session_id"]:
            raise ValueError("Contexte étranger")
        self.incomplete = m["state"] != "closed"
        if m["state"] not in ("recording", "closed", "interrupted"):
            raise ValueError("État inconnu")
        if self.incomplete:
            if not self.recover:
                raise ValueError("Session interrompue, rouvrir avec recover=True")
            self.warnings.append("Session interrompue, seules les parties closes sont lisibles")
        self.parts = list(self._records("parts", "part"))
        self.events = list(self._records("events", "event"))
        self._tracking = defaultdict(lambda: ([], []))
        for event in self.events:
            sample = index(event["sample"])
            if event["type"] == "tracking_snapshot":
                key = event["product"], event["segment_id"], event["epoch"]
                samples, changes = self._tracking[key]
                if samples and sample < samples[-1]:
                    raise ValueError("Pointage hors chronologie")
                samples.append(sample)
                changes.append(event)
            if not event["type"]:
                raise ValueError("Événement sans type")
        examples = {}
        for seg in m["segments"]:
            bounded = Range.parse(seg)
            if seg["session_id"] != self.session:
                raise ValueError("Segment étranger")
            if "example_frame" in seg:
                examples[seg["segment_id"]] = seg["example_frame"]
                if index(seg["example_frame"]["first_sample"]) != bounded.start:
                    raise ValueError("Indice du segment incohérent")
        cursors = defaultdict(int)
        for part in self.parts:
            product = part["product"]
            if index(part["first_product_sample"]) != cursors[product]:
                raise ValueError("Curseur produit incohérent")
            interval = Range.parse(part)
            if (part["status"] != "closed" or type(part["count"]) is not int
                    or interval.count != part["count"] or part["part_id"] in self._headers):
                raise ValueError("Registre incohérent")
            cursors[product] += interval.count
            frame = part.get("frame") or examples[part["segment_id"]]
            source = _path(self.path, part["file"])
            metadata = _path(self.path, part["metadata"])
            if source.suffix != ".sigmf-data" or metadata != source.with_suffix(".sigmf-meta"):
                raise ValueError("Noms de paire SigMF incompatibles")
            sig = formats.inspect_sigmf(source, metadata, part["sha256"])
            g = sig["global"]
            fmt = g["core:datatype"]
            fs = g["core:sample_rate"]
            center = sig["captures"][0].get("core:frequency")
            rf = m.get("rf") or {}
            if (len(sig["captures"]) != 1 or fmt != part["format"]
                    or part["bytes"] != interval.count*formats.WIDTH[fmt]
                    or source.stat().st_size != part["bytes"]
                    or frame["session_id"] != self.session
                    or frame["segment_id"] != part["segment_id"]
                    or frame["order"] != "IQ" or frame["byte_order"] != "little"
                    or frame["format"] != ("CF32" if fmt == "cf32_le" else "CS16")
                    or frame["count"] != interval.count
                    or frame["fs_num"]/frame["fs_den"] != fs
                    or frame.get("center_hz_effective", rf.get("center_hz_effective")) != center
                    or index(frame["first_sample"]) != interval.start):
                raise ValueError("Partie incompatible avec le contrat IQ")
            index(frame["epoch"])
            index(frame["time"]["sample_anchor"])
            self._headers[part["part_id"]] = (frame, fs, center, sig)
            self._signatures[part["part_id"]] = self._signature(part)
        self._settings = self._linked("analyses", "analysis")
        self._results = self._linked("results", "MeasurementResult")
        ids = {item["analysis_id"] for item in self._settings}
        if (len(ids) != len(self._settings) or any(row["analysis_id"] not in ids
                for row in self._results) or any(row.get("parent") is not None
                and row["parent"] not in ids for row in self._settings)):
            raise ValueError("Lien résultat ou parent introuvable")

    def _linked(self, key, schema):
        records = []
        for name in self.manifest[key]:
            data = json.loads(_load(_path(self.path, name)))
            version(data, schema, self.session)
            self._check_links(data)
            records.append(data)
        return records

    def _check_links(self, data):
        if not data.get("analysis_id") or not set(data["parts"]).issubset(self._headers):
            raise ValueError("Référence d'analyse inconnue")
        part_ids = set(data["parts"])
        ranges = sorted((index(p["source_start"]), index(p["source_end_exclusive"]))
                        for p in self.parts if p["part_id"] in part_ids)
        for value in data["used"]:
            span = Range.parse(value)
            frontier = span.start
            for left, right in ranges:
                if left > frontier:
                    break
                frontier = max(frontier, right)
            if span.stop > frontier:
                raise ValueError("Analyse hors de la plage IQ conservée")

    def _signature(self, part):
        signature = []
        for field in ("file", "metadata"):
            info = _path(self.path, part[field]).stat()
            signature.append((info.st_size, info.st_mtime_ns, info.st_ino))
        return signature

    def _check_current(self, part):
        try:
            if self._signature(part) != self._signatures[part["part_id"]]:
                raise ValueError("Partie IQ modifiée, rouvrir pour contrôler les empreintes")
        except OSError as exc:
            raise ValueError("IQ ou métadonnées supprimés ou inaccessibles") from exc

    def availability(self, start, stop, product="A", *, segment=None):
        """Fast selection check. SHA validation remains mandatory when opening a session."""
        if type(start) is not int or type(stop) is not int or not 0 <= start < stop:
            return False, "Bornes de sélection invalides"
        expected, identity = start, None
        for part in self.parts:
            if part["product"] != product or segment is not None and part["segment_id"] != segment:
                continue
            r = Range.parse(part)
            if r.stop <= start or r.start >= stop:
                continue
            first = r.start + max(0, -((r.start-start)//r.stride))*r.stride
            if first >= min(r.stop,stop):
                continue
            frame, rate, center, _ = self._headers[part["part_id"]]
            key = (part["segment_id"], frame["stream_id"], frame["source_id"], frame["epoch"],
                   frame.get("server_run_id"), frame.get("channel"), rate, center,
                   frame.get("gain_db"), r.stride)
            if (identity is None and first >= start+r.stride or identity is not None
                    and (identity != key or first != expected)):
                return False, "Sélection discontinue ou ambiguë"
            try:
                self._check_current(part)
            except ValueError as exc:
                return False, str(exc)
            expected, identity = r.stop, key
        if identity is None or expected < stop:
            return False, "IQ indisponibles pour la sélection"
        return True, ""

    def frames(self, product="A", start=None, stop=None, block=65536, *, segment=None):
        """start and stop are always source indices. Part boundaries do not reset state."""
        if (type(block) is not int or block <= 0
                or any(x is not None and (type(x) is not int or x < 0) for x in (start, stop))
                or start is not None and stop is not None and stop <= start):
            raise ValueError("Bornes de lecture invalides")
        for p in self.parts:
            if p["product"] != product or segment is not None and p["segment_id"] != segment:
                continue
            r = Range.parse(p)
            a = 0 if start is None else max(0, -((r.start-start)//r.stride))
            b = r.count if stop is None else min(r.count, -((r.start-stop)//r.stride))
            if b <= a:
                continue
            self._check_current(p)
            h, fs, center, sig = self._headers[p["part_id"]]
            origin = index(h.get("origin", h["time"]["sample_anchor"]))
            gain = h.get("gain_db", (self.manifest.get("rf") or {}).get("gain_db"))
            meta = {**h.get("extra", {}), "time": h["time"], "quality": h["quality"],
                    "format": h["format"], "server_run_id": h.get("server_run_id"),
                    "channel": h.get("channel", 0), "stride": r.stride,
                    "part_id": p["part_id"], "annotations": sig["annotations"]}
            width = formats.WIDTH[p["format"]]
            with _path(self.path, p["file"]).open("rb") as file:
                file.seek(width*a)
                samples, updates = self._tracking.get((product, h["segment_id"], h["epoch"]), ([], []))
                pos = a
                while pos < b:
                    first = r.start + pos*r.stride
                    idx = bisect_right(samples, first)
                    n = min(block, b-pos)
                    if idx < len(samples):
                        n = min(n, (samples[idx]-first + r.stride-1)//r.stride)
                    data = file.read(n*width)
                    if len(data) != n*width:
                        raise ValueError("Partie tronquée en cours de lecture")
                    info = dict(meta, source_start=str(first))
                    if idx:
                        update = updates[idx-1]
                        info.update(update["snapshot"])
                        state = deepcopy(update["state"])
                        if state and state.get("age_s") is not None:
                            state["age_s"] += (first-samples[idx-1]) / (r.stride*fs)
                        info["quality"] = dict(meta["quality"], pointing=state)
                    if pos:
                        info.pop("discontinuity", None)
                    yield Frame(formats.decode(data, p["format"]), first, fs, center, origin,
                                self.session, h["source_id"], h["stream_id"], index(h["epoch"]),
                                p["segment_id"], gain, info)
                    pos += n

    def extract(self, start, stop, product="A", *, segment=None):
        """Reject missing samples and ambiguous selections crossing source identities."""
        buffers, expected, key = [], start, None
        for frame in self.frames(product, start, stop, segment=segment):
            stride = frame.meta["stride"]
            identity = frame.identity, frame.fs, frame.center, frame.gain, stride
            if (key is not None and (key != identity or frame.first != expected)
                    or key is None and not start <= frame.first < start + stride):
                raise ValueError("Sélection discontinue ou ambiguë")
            buffers.append(frame.iq)
            key, expected = identity, frame.first + stride*frame.count
        if not buffers or expected < stop:
            raise ValueError("IQ indisponibles pour la sélection")
        return np.concatenate(buffers)

    def analyses(self):
        return deepcopy(self._settings)

    def results(self):
        return deepcopy(self._results)

    def save_analysis(self, settings, result, arrays=None, parent=None):
        """Publish a new, linked immutable analysis and result in a closed session."""
        if self.incomplete:
            raise ValueError("Session interrompue en lecture seule")
        if parent is not None and not any(a["analysis_id"] == parent for a in self._settings):
            raise ValueError("Analyse parente inconnue")
        analysis, measurement = uuid.uuid4().hex, uuid.uuid4().hex
        used = settings.get("used", [Range.parse(p).as_json() for p in self.parts
                                     if p["product"] == settings.get("product", "A")])
        if not used:
            raise ValueError("Aucune plage IQ utilisée par cette analyse")
        links = dict(session_id=self.session, analysis_id=analysis, engine="DeepSpaceDSP/1.0",
                     parts=settings.get("parts", list(self._headers)), used=used,
                     excluded=settings.get("excluded", []))
        config = {**settings, **links, "schema": "analysis/1.0", "parent": parent}
        row = {**result, **links, "schema": "MeasurementResult/1.0", "result_id": measurement,
               "provenance": self.manifest.get("provenance", "unknown")}
        self._check_links(config)
        files = (f"analyses/{analysis}/analysis.json", f"results/{measurement}/measurement.json")
        for name in files:
            _path(self.path, name).parent.mkdir(parents=True, exist_ok=False)
        dest = _path(self.path, files[1]).parent
        if arrays:
            if any(not re.fullmatch(r"[a-zA-Z0-9_]+", k)
                   or np.asarray(v).dtype.kind not in "biufc" for k, v in arrays.items()):
                raise ValueError("Tableau numérique attendu")
            np.savez(dest/"data.npz", **arrays)
            row["data"] = (dest/"data.npz").relative_to(self.path).as_posix()
        with (dest/"measurement.csv").open("x", encoding="utf-8", newline="") as file:
            table = csv.writer(file)
            table.writerow(row)
            table.writerow([_json(x) if isinstance(x, (list, dict, tuple)) else x
                            for x in row.values()])
            _sync(file)
        publish(self.path/files[0], config)
        publish(self.path/files[1], row)
        current = json.loads(_load(self.path/"session.json"))
        if current != self.manifest:
            raise ValueError("Session modifiée, rouvrir avant publication")
        current["analyses"].append(files[0])
        current["results"].append(files[1])
        publish(self.path / "session.json", current)
        self.manifest = current
        self._settings.append(deepcopy(config))
        self._results.append(deepcopy(row))
        return analysis


class Replay:
    """Pull-based player. Generation changes require the consumer to restart its analysis."""

    def __init__(self, reader, start, stop, *, speed=1, loop=False, block=65536):
        if not 0 < speed < math.inf or not 0 <= start < stop:
            raise ValueError("Plage ou vitesse invalide")
        self.reader, self.start, self.stop = reader, start, stop
        self.speed, self.loop, self.block = speed, loop, block
        self.paused, self.generation = False, 0
        self.seek(start)

    def seek(self, sample):
        if not self.start <= sample < self.stop:
            raise ValueError("Saut hors sélection")
        self.generation += 1
        self._frames = self.reader.frames(start=sample, stop=self.stop, block=self.block)
        self.deadline = 0

    def poll(self, now=None):
        now = time.monotonic() if now is None else now
        if self.paused or now < self.deadline:
            return None
        frame = next(self._frames, None)
        if frame is None and self.loop:
            self.seek(self.start)
            frame = next(self._frames, None)
        if frame is not None:
            self.deadline = now + frame.count/frame.fs/self.speed
        return frame

    def close(self):
        """Release the active file immediately, including when paused between blocks."""
        self.paused = True
        self._frames.close()
