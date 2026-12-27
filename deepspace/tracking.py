"""Interpolation Antrack différée. Seule B attend la borne droite publiée."""

from collections import deque
from dataclasses import replace
from math import ceil, pi

import numpy as np

from .aim import in_band
from .axes import AxisContext
from .dsp import Channel, Windows, prepare
from .live import _clock_anchor
from .model import Law, RF
from .telemetry import CatalogueEntry, _utc


CONTINUOUS = "Antrack/continuous"


class TrackingEngine:
    """Une génération par série valide, sans mélange de cibles ni extrapolation."""

    def __init__(self, cfg, rf=None, budget=48 << 20):
        self.cfg, self.rf, self.budget = cfg, rf, budget
        self.last = self.clock = None
        self.wide = Windows(cfg.a)
        self.revision = 0
        self.quality = {}
        self._stop("En attente du modèle")

    def _stop(self, reason):
        self.key = self.last_report = self.current_law = self.anchor = None
        self.channel = self.narrow = None
        self.pending = deque()
        self.pending_bytes = self.count = 0
        self.total = None
        self.reason = reason

    def _update(self, f, state, rf):
        """Conserver la primitive du NCO quand le début de la table glisse."""
        report = state["session_id"], state["sequence"]
        if report == self.last_report:
            return False
        msg = f.meta["antrack"]
        if (msg["session_id"], msg["sequence"]) != report:
            raise ValueError("Époques du pointage incohérentes")
        sample = _utc(msg["target"]["doppler"]["sample_utc"])
        entry = CatalogueEntry(**f.meta["target"])
        entry.value_at(sample)
        table = f.meta.get("doppler_table") or ()
        if not table:
            self.last_report = report
            if self.current_law:
                raise ValueError("Série interrompue")
            return False
        points = tuple((t - self.anchor, rf.a(entry.value_at(t) * factor))
                       for t, factor in table if entry.start_utc_s is None or t >= entry.start_utc_s)
        if len(points) < 2:
            return False
        if table[-1][0] != sample or table[-1][1] != state["factor"]:
            raise ValueError("Facteur hors de sa série")
        if any(not 0 < t - s <= 3 for (s, _), (t, _) in zip(points, points[1:])):
            raise ValueError("Série Antrack discontinue")
        phase = self.cfg.law.phase0
        old = self.current_law
        if old is not None:
            last = old.table[-1]
            if last not in points:
                raise ValueError("Publications manquantes ou révisées")
            if last == points[-1]:
                self.last_report = report
                return False
            # Garder le centre de toute fenêtre B en attente, ses ailes FIR et
            # un historique de 60 s au moins pour le curseur.
            radius = self.channel.radius if self.channel else 0
            support = (self.cfg.b.n * self.cfg.factor + 2 * radius) / f.fs
            cutoff = last[0] - max(60., support)
            cut = 0
            while cut + 1 < len(old.table) and old.table[cut + 1][0] <= cutoff:
                cut += 1
            phase = old.phase0
            if cut:
                phase = (phase + 2 * pi * old.evaluate(old.table[cut][0])[1]) % (2 * pi)
            points = old.table[cut:] + points[points.index(last) + 1:]
        if len(points) > 4096:
            raise ValueError("Trop de points pour cette durée de FFT")
        self.current_law = Law(source=CONTINUOUS, target=state["target"], table=points,
                               valid_until=points[-1][0], phase0=float(phase), bias=self.cfg.law.bias)
        self.last_report = report
        return True

    def _get_span(self, f):
        """Retirer exactement les IQ couverts. La dernière date ouvre le prochain intervalle."""
        law = self.current_law
        left = f.origin + ceil(law.table[0][0] * f.fs)
        right = f.origin + ceil(law.table[-1][0] * f.fs)
        chunks = []
        first = None
        while self.pending and self.pending[0].first < right:
            item = self.pending.popleft()
            self.pending_bytes -= item.iq.nbytes
            start, end = max(item.first, left), min(item.end, right)
            if start < end:
                if first is None:
                    first = item.slice(start, end)
                chunks.append(item.iq[start - item.first:end - item.first])
            if end < item.end:
                tail = item.slice(end, item.end)
                self.pending.appendleft(tail)
                self.pending_bytes += tail.iq.nbytes
                break
        if first is None:
            return None
        return replace(first, iq=np.concatenate(chunks), meta={**first.meta,
                       "tracking_revision": self.revision, "model_publication": self.last_report,
                       "model_epoch_utc_s": self.anchor, "model_units": "Hz in A, s from origin"})

    def _correct(self, f):
        law = self.current_law
        if not in_band(f, self.cfg, law):
            raise ValueError("Hors bande")
        cfg = replace(self.cfg, law=law)
        if self.channel is None:
            self.channel = Channel(cfg.factor, law)
            self.narrow = Windows(cfg.b, cfg.factor, self.channel.radius, law, self.revision > 1)
        self.channel.law = self.narrow.law = law
        rows, outputs = [], []
        # Borner les tableaux temporaires du NCO, même à plusieurs Méch/s.
        for start in range(f.first, f.end, 65536):
            part = f.slice(start, min(start + 65536, f.end))
            x, self.quality = prepare(part, cfg)
            z = self.channel.push(replace(part, iq=x))
            if z is not None:
                rows.extend(self.narrow.feed(z))
                outputs.append(z)
        for row in rows:
            if self.total is None:
                self.total = np.zeros_like(row.psd)
            self.total += row.psd
            self.count += 1
        self.reason = None
        if len(outputs) > 1:
            return rows, replace(outputs[0], iq=np.concatenate([x.iq for x in outputs]))
        return rows, outputs[0] if outputs else None

    def process(self, frame):
        old = self.last
        clock = AxisContext.from_frame(frame)
        if old and (frame.identity != old.identity or frame.first != old.end
                    or (frame.fs, frame.center, frame.origin, frame.gain) !=
                    (old.fs, old.center, old.origin, old.gain) or frame.meta.get("discontinuity")):
            self.wide = Windows(self.cfg.a, gap=True)
            self._stop("Rupture IQ")
        elif self.clock and clock.clock_changed(self.clock):
            self._stop("Changement d’horloge")
        self.last, self.clock = frame, clock
        a = self.wide.feed(frame)
        state = frame.meta.get("quality", {}).get("pointing") or {}
        try:
            if clock.utc_origin is None:
                raise ValueError("UTC IQ absent")
            if not state.get("factor"):
                raise ValueError(state.get("reason") or "Pointage non associé")
            if state.get("age_s") is None or not 0 <= state["age_s"] <= 3.:
                raise ValueError("Modèle expiré")
            target = frame.meta["target"]
            key = (state["session_id"], state["generation"], state["target"], target)
            if self.key != key:
                self._stop("En attente de deux points datés")
                self.revision += 1
                self.key = key
                self.anchor = _clock_anchor(frame)
            rf = replace(self.rf, center=frame.center) if self.rf else RF(frame.center)
            changed = self._update(frame, state, rf)
            self.pending.append(frame)
            self.pending_bytes += frame.iq.nbytes
            if self.pending_bytes > self.budget or len(self.pending) > 65536:
                raise ValueError("Attente Antrack saturée")
            if changed:
                span = self._get_span(frame)
                if span is not None:
                    b, z = self._correct(span)
                    return a, b, z
                self.reason = "En attente de la borne droite"
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            self._stop(str(exc))
        return a, [], None
