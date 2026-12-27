"""Projection temporelle d'Antrack et contexte de station indépendant du matériel."""

from collections import deque
from dataclasses import asdict, dataclass, replace
from datetime import datetime
import json
from math import isfinite
from pathlib import Path
import socket
from threading import RLock


def _utc(text):
    if not isinstance(text, str):
        raise ValueError("Époque ISO 8601 requise")
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None or dt.utcoffset().total_seconds() != 0:
        raise ValueError("Date UTC explicite requise")
    return dt.timestamp()


def _number(value):
    return type(value) in (float, int) and isfinite(value)


def _mapping(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Clé JSON dupliquée")
    return result


def _finite(value):
    if not isfinite(float(value)):
        raise ValueError("Valeur JSON non finie")
    return float(value)


def json_message(raw):
    obj = json.loads(raw, object_pairs_hook=_mapping, parse_constant=_finite, parse_float=_finite)
    if not isinstance(obj, dict):
        raise ValueError("Objet JSON attendu")
    return obj


def _validate_pointing(message):
    if (message.get("type") != "pointing" or type(message.get("version")) is not int
            or message["version"] != 1 or message.get("stream") not in ("live", "simulation")
            or not message.get("session_id") or type(message.get("sequence")) is not int
            or not all(isinstance(message.get(k), dict) for k in ("target", "antenna", "setpoint", "error"))):
        raise ValueError("Message Antrack Pointing v1 invalide")
    _utc(message.get("published_at"))
    target = message["target"]
    doppler = target.get("doppler")
    if not isinstance(doppler, dict):
        raise ValueError("Objet Doppler manquant")
    for item in (target, message["antenna"], message["setpoint"], message["error"]):
        for key in ("az_deg", "el_deg", "age_s", "distance_km"):
            if item.get(key) is not None and (not _number(item[key])
                    or key in ("age_s", "distance_km") and item[key] < 0):
                raise ValueError(f"{key} non numérique")
    factor = doppler.get("factor")
    if factor is not None and (not _number(factor) or factor <= 0):
        raise ValueError("Facteur Doppler invalide")
    if doppler.get("sample_utc") is not None:
        _utc(doppler["sample_utc"])
    return message


class PointingLines:
    """Réassembler les octets avant le décodage UTF-8. LF compris dans la limite."""

    def __init__(self):
        self.tail = b""

    def feed(self, chunk):
        lines = (self.tail + chunk).split(b"\n")
        self.tail = lines.pop()
        if len(self.tail) >= 65536 or any(len(line) >= 65536 for line in lines):
            self.tail = b""
            raise ValueError("Ligne Antrack trop longue")
        return [_validate_pointing(json_message(line.decode("utf8"))) for line in lines]


def pointing_frames(stop, host="127.0.0.1", port=8877, *, on_error=None):
    """Client passif. Toute reconnexion repart sur une nouvelle frontière de ligne."""
    while not stop.is_set():
        reader = PointingLines()
        try:
            with socket.create_connection((host, port), timeout=1.) as connection:
                connection.settimeout(.2)
                while not stop.is_set():
                    try:
                        chunk = connection.recv(8192)
                    except TimeoutError:
                        continue
                    if not chunk:
                        raise ConnectionError("Antrack déconnecté")
                    yield from reader.feed(chunk)
        except (OSError, ValueError, RecursionError) as error:
            if on_error:
                on_error(str(error))
            stop.wait(1.)


class PointingHistory:
    """Suivi borné des publications. Le journal de session conserve l'historique long."""

    def __init__(self, limit=4096):
        self._rows = deque(maxlen=limit)
        self._lock = RLock()
        self._points = ()

    def add(self, message):
        valid = _validate_pointing(message)
        t = _utc(valid["published_at"])
        target = valid["target"]
        key = (valid["session_id"], valid["stream"], target.get("name"), target.get("object_type"))
        with self._lock:
            generation = 1
            if self._rows:
                previous, generation, last_key, last, _ = self._rows[-1]
                if t < previous or (key[0] == last_key[0] and valid["sequence"] <= last["sequence"]):
                    raise ValueError("Publication Antrack ancienne ou dupliquée")
                if key != last_key or t-previous > 3 or self._state(self._rows[-1], previous, .5)["reason"]:
                    generation += 1
                    self._points = ()
            current = (t, generation, key, valid)
            sample = target["doppler"].get("sample_utc")
            if self._state(current, t, .5)["factor"] is None:
                self._points = ()
            else:
                point = (_utc(sample), target["doppler"]["factor"])
                if self._points and (point[0] - self._points[-1][0] > 3
                        or point[0] < self._points[-1][0]
                        or point[0] == self._points[-1][0] and point != self._points[-1]):
                    generation += 1
                    current = (t, generation, key, valid)
                    self._points = ()
                if not self._points or point != self._points[-1]:
                    self._points = (*self._points[-7:], point)
            self._rows.append((*current, self._points))
        return t

    def at(self, utc_s, cadence=.5, *, points=False):
        """État connu à l'instant IQ. Aucune association si l'UTC n'est pas fourni."""
        result = dict(target=None, factor=None, age_s=None, stale=True, reason="UTC IQ absent",
                      message=None, generation=None)
        if utc_s is None:
            return result
        with self._lock:
            record = next((row for row in reversed(self._rows) if row[0] <= utc_s), None)
        if record is None:
            return dict(result, reason="Aucun point à cette date")
        state = self._state(record, utc_s, cadence)
        if points:
            state["points"] = record[4]
        return state

    @staticmethod
    def _state(record, utc_s, cadence):
        published, generation, key, msg = record[:4]
        target = msg["target"]
        doppler = target["doppler"]
        age = utc_s - published + (target.get("age_s") or 0.)
        stamp = doppler.get("sample_utc")
        sample = None if stamp is None else _utc(stamp)
        if sample is not None:
            age = max(age, utc_s - sample)
        reason = target.get("reason") or doppler.get("reason")
        if not key[2]:
            reason = "Cible inconnue"
        elif sample is None or sample > utc_s:
            reason = "Époque Doppler indisponible"
        elif age > 3.:
            reason = "Modèle expiré"
        elif doppler.get("quality") not in ("modeled", "interpolated") or doppler.get("factor") is None:
            reason = "Doppler indisponible"
        return dict(target=key[2], factor=None if reason else doppler["factor"], age_s=age,
                    stale=age >= (3*cadence if cadence else 5.), reason=reason,
                    message=msg, generation=generation)

    def latest(self):
        with self._lock:
            return self._rows[-1][3] if self._rows else None

    def table(self, nominal_hz, limit=None):
        """Dernière série contiguë de points datés. Fréquences ciel reçues en Hz."""
        points = {}
        with self._lock:
            previous = None
            for record in reversed(self._rows):
                stamp, generation, _, msg = record[:4]
                if generation != self._rows[-1][1]:
                    break
                state = self._state(record, stamp, .5)
                if state["factor"] is None:
                    break
                t = _utc(msg["target"]["doppler"]["sample_utc"])
                if previous is not None and not 0 <= previous-t <= 3:
                    break
                points.setdefault(t, nominal_hz * state["factor"])
                previous = t
                if limit and len(points) >= limit:
                    break
        if len(points) < 2:
            raise ValueError("Deux points Antrack consécutifs datés sont nécessaires")
        return tuple(zip(*sorted(points.items())))


@dataclass(frozen=True)
class CatalogueEntry:
    name: str
    hz: float
    source: str
    start_utc_s: float | None = None
    end_utc_s: float | None = None
    upper_hz: float | None = None
    aliases: tuple = ()
    band: str | None = None
    transmission: str | None = None
    polarization: str | None = None
    confidence: str | None = None
    overrides: dict | None = None

    def __post_init__(self):
        if (not self.name or not self.source or not _number(self.hz) or self.hz <= 0
                or any(x is not None and not _number(x) for x in
                       (self.upper_hz, self.start_utc_s, self.end_utc_s))
                or self.upper_hz is not None and self.upper_hz < self.hz
                or self.start_utc_s is not None and self.end_utc_s is not None
                and self.start_utc_s >= self.end_utc_s):
            raise ValueError("Entrée de catalogue incohérente")

    def value_at(self, at):
        if ((self.start_utc_s is not None and at < self.start_utc_s)
                or (self.end_utc_s is not None and at >= self.end_utc_s)):
            raise ValueError("Fréquence hors validité")
        return self.hz

    def record(self):
        return asdict(self)

    def override(self, hz, at):
        return replace(self, hz=hz, upper_hz=None, source="manual", start_utc_s=at,
                       end_utc_s=None, confidence=None, overrides=self.record())


def references(path=None):
    """Import local ReferenceEvent. Conserver les valeurs inconnues, sans inférence UTC."""
    if path is None:
        return []
    raw = Path(path).read_text(encoding="utf-8-sig")
    try:
        events = [json_message(raw)]
    except json.JSONDecodeError:
        events = [json_message(line) for line in raw.splitlines() if line.strip()]
    for item in events:
        if (not str(item.get("schema")).startswith("ReferenceEvent/1.")
                or not all(item.get(k) for k in ("ref_id", "revision", "status", "source", "time_domain"))
                or not all(k in item for k in ("physical_utc", "uncertainty_s"))):
            raise ValueError("ReferenceEvent v1 incomplet ou incompatible")
        _utc(item.get("observed_utc"))
        if item["physical_utc"] is not None:
            _utc(item["physical_utc"])
        delta = item["uncertainty_s"]
        if delta is not None and (not _number(delta) or delta < 0):
            raise ValueError("Incertitude temporelle invalide")
    return events
