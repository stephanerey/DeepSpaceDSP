"""Integrate complex-window PSDs in linear units and resume reductions from disk."""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import math
import os
from pathlib import Path
from uuid import uuid4

import numpy as np

from .dsp import Config, Engine, FFT, Spectrum
from .storage import Reader, Range, publish


@dataclass(frozen=True)
class Chunk:
    number: int
    start: int
    stop: int
    t0: float
    t1: float
    weight: float
    count: int
    useful_s: float
    psd: np.ndarray
    noise: float
    quality: dict


@dataclass(frozen=True)
class Integration:
    hz: np.ndarray
    psd: np.ndarray
    sum_power: np.ndarray
    sum_weight: np.ndarray
    sum_weight2: np.ndarray
    m_eff: np.ndarray
    sigma: np.ndarray
    masked_fraction: np.ndarray
    times: np.ndarray
    convergence: np.ndarray
    weights: np.ndarray
    useful_s: float
    rejected_s: float
    count: int
    used: list
    chunks: list[Chunk]


def _ratio(top, bottom):
    return np.divide(top, bottom, out=np.full_like(top, np.nan, dtype=float), where=bottom > 0)


def _union(intervals):
    merged = []
    for start, stop in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = merged[-1][0], max(stop, merged[-1][1])
        else:
            merged.append((start, stop))
    return merged


def _duration(merged, fs):
    return sum(b-a for a, b in merged)/fs


def _window_weights(times, base, mode, size, tau, masks):
    """Expand exp(-dt/tau) backwards so even masked bins retain their own last time."""
    if mode == "cumulative":
        return base
    if mode in ("instant", "sliding"):
        if mode == "instant":
            size = 1
        if type(size) is not int or size < 1:
            raise ValueError("Nombre de fenêtres invalide")
        selected = np.flatnonzero(base)
        base[selected[:-size]] = 0
        return base
    if mode != "exponential" or not math.isfinite(tau) or tau <= 0:
        raise ValueError("Mode inconnu ou constante de temps invalide")
    # For bin k, the coefficient of value i is alpha_i times all subsequent decays.
    # Start with alpha=1 at the first valid measurement in that bin.
    width = masks.shape[1] if masks is not None else 1
    last = np.full(width, np.nan)
    alpha = np.zeros((len(times), width))
    for i, t in enumerate(times):
        if base[i] == 0:
            continue
        valid = ~masks[i] if masks is not None else np.ones(1, bool)
        delta = t-last[valid]
        alpha[i, valid] = np.where(np.isnan(delta), 1., -np.expm1(-delta/tau))
        last[valid] = t
    tail = np.ones(width)
    for i in reversed(range(len(times))):
        decay = 1-alpha[i]
        alpha[i] *= base[i]*tail
        tail *= decay
    return alpha


def integrate(rows, weights=None, excluded=(), mask=None, chunk_s=60., fft=None,
              mode="cumulative", size=10, tau=60., target_hz=0., *, quality=None,
              chunk_overlap_s=0., white_noise=True):
    """Rows are from one calibrated segment in increasing order.

    `weights` maps zero-based chunk numbers to weights, or supplies one weight
    per input row. A True mask suppresses a bin. All exclusions use absolute
    source indices. The reported uncertainty is conditional on white complex
    Gaussian noise and externally fixed weights. Set white_noise=False if unknown.
    """
    rows = list(rows)
    if not rows or not 0 <= chunk_overlap_s < chunk_s or not math.isfinite(chunk_s):
        raise ValueError("Fenêtres ou durée de tronçon invalides")
    ref = rows[0]
    hz = np.asarray(ref.hz)
    n = len(hz)
    span = ref.stop-ref.start
    fs = span / (ref.t1-ref.t0)
    if n < 2 or span <= 0 or fs <= 0:
        raise ValueError("Fenêtre incohérente")
    seen, keep = {}, []
    for i, row in enumerate(rows):
        if (row.segment != ref.segment or not np.array_equal(row.hz, hz)
                or row.stop-row.start != span or row.enbw != ref.enbw
                or row.psd.shape != hz.shape or row.t1 <= row.t0
                or not math.isclose((row.t1-row.t0)*fs, span, rel_tol=1e-7)
                or not np.isfinite(row.psd).all() or np.any(row.psd < 0)):
            raise ValueError("Isoler les segments, grilles et étalonnages compatibles")
        if row.start in seen:
            if not np.array_equal(row.psd, seen[row.start]):
                raise ValueError("Deux puissances pour la même fenêtre")
            continue
        if keep and row.start < rows[keep[-1]].start:
            raise ValueError("Fenêtres désordonnées")
        seen[row.start] = row.psd
        keep.append(i)
    shape = len(rows), n
    masks = None if mask is None else np.broadcast_to(np.asarray(mask, bool), shape)
    if masks is not None and len(keep) != len(rows):
        masks = masks[keep]
    rows = [rows[i] for i in keep]
    starts = [r.start for r in rows]
    stops = [r.stop for r in rows]
    times = np.array([r.t1 for r in rows])
    # Each window belongs once, at its last sample, including across chunk boundaries.
    chunk_width = max(1, round(chunk_s*fs))
    hop = max(1, round((chunk_s-chunk_overlap_s)*fs))
    numbers = [max(0, (b-ref.start-chunk_width+hop-1)//hop) for b in stops]
    if weights is None or isinstance(weights, dict):
        base = np.array([(weights or {}).get(i, 1.) for i in numbers], float)
    else:
        base = np.broadcast_to(np.asarray(weights, float), (shape[0],))[keep]
    if not np.isfinite(base).all() or (base < 0).any():
        raise ValueError("Poids négatif ou non fini")
    for left, right in excluded:
        if not 0 <= left < right:
            raise ValueError("Exclusion non valide")
        # Remove every affected window including the filter support.
        for i, row in enumerate(rows):
            if row.start-row.radius < right and row.stop+row.radius > left:
                base[i] = 0
    if masks is not None:
        base[masks.all(axis=1)] = 0.
    effective = _window_weights(times, base.copy(), mode, size, tau, masks)
    if mode in ("sliding", "instant"):
        base = effective
    win = None
    if fft is not None:
        if fft.n * fft.pad != n or span % fft.n:
            raise ValueError("Incompatibilité entre fenêtre et grille")
        _, win, _, bw = fft.grid(fs*fft.n/span)
        if not np.isclose(bw, ref.enbw, rtol=1e-7):
            raise ValueError("Fenêtre ou ENBW différente")
    k = int(np.argmin(abs(hz-target_hz)))
    total, w, w2, cov, hits = np.zeros((5, n))
    convergence = np.full(len(rows), np.nan)
    active, chunks = deque(), []
    used = []
    local_used = []
    local_sum, local_weight = np.zeros((2, n))
    chunk_start, chunk_weight = 0, 0.
    correlations = {}
    unknown_covariance = False
    for i, row in enumerate(rows):
        valid = np.ones(n, bool) if masks is None else ~masks[i]
        a = effective[i]*valid
        while active and active[0][0] <= row.start:
            active.popleft()
        if np.any(a):
            used.append((row.start, row.stop))
            local_used.append((row.start, row.stop))
            for end, previous in active:
                if win is None:
                    unknown_covariance = True
                    break
                delay, remainder = divmod(row.stop-end, span//fft.n)
                if remainder:
                    unknown_covariance = True
                    break
                if delay not in correlations:
                    correlations[delay] = (np.dot(win[delay:], win[:-delay])/np.dot(win, win))**2
                cov += 2*correlations[delay]*a*previous
            active.append((row.stop, a))
            total += a*row.psd
            w += a
            w2 += a*a
            hits += a > 0
        if w[k] > 0:
            convergence[i] = total[k]/w[k]
        local_sum += valid*row.psd
        local_weight += valid
        chunk_weight += base[i]
        if i+1 == len(rows) or numbers[i+1] != numbers[i]:
            spectrum = _ratio(local_sum, local_weight)
            finite = np.isfinite(spectrum)
            noise = float(np.median(spectrum[finite])) if finite.any() else math.nan
            first = rows[chunk_start]
            chunks.append(Chunk(numbers[i], first.start, row.stop, first.t0, row.t1,
                                float(chunk_weight/(i-chunk_start+1)), len(local_used),
                                _duration(_union(local_used), fs), spectrum, noise,
                                dict((quality or {}).get(numbers[i], {}))))
            local_sum.fill(0.)
            local_weight.fill(0.)
            local_used.clear()
            chunk_start, chunk_weight = i+1, 0.
    psd = _ratio(total, w)
    m_eff = _ratio(w*w, w2+cov)
    if not white_noise or unknown_covariance:
        m_eff.fill(np.nan)
    useful = _union(used)
    seconds = _duration(useful, fs)
    rejected = (stops[-1] - starts[0])/fs - seconds
    return Integration(hz, psd, total, w, w2, m_eff, psd/np.sqrt(m_eff), 1.-hits/len(rows),
                       times, convergence, base, seconds, rejected, len(used), useful, chunks)


@dataclass(frozen=True)
class Job:
    id: str
    resumed_at: int
    cursor: int
    durable_cursor: int
    complete: bool
    rows: list[Spectrum]
    quality: dict
    events: list
    warnings: list
    config: Config
    chunk_s: float

    def reduce(self, **options):
        return integrate(self.rows, fft=self.config.b, chunk_s=self.chunk_s,
                         quality=self.quality, **options)

    def save(self, reader, *, parent=None, **options):
        result = self.reduce(**options)
        params = dict(checkpoint=self.id, processing=asdict(self.config), chunk_s=self.chunk_s,
                      used=[Range(a, b).as_json() for a, b in result.used],
                      weights=result.weights.tolist(), mode=options.get("mode", "cumulative"),
                      size=options.get("size", 10), tau=options.get("tau", 60.),
                      target_hz=options.get("target_hz", 0.),
                      white_noise=options.get("white_noise", True),
                      chunk_overlap_s=options.get("chunk_overlap_s", 0.),
                      mask="mask" if options.get("mask") is not None else [],
                      excluded=[Range(a,b).as_json() for a,b in options.get("excluded", ())])
        arrays = dict(hz=result.hz, psd_FS_Hz=result.psd, time_s=result.times,
                      convergence_FS_Hz=result.convergence, sigma_FS_Hz=result.sigma,
                      sum_a=result.sum_weight, sum_a2=result.sum_weight2, sum_aS=result.sum_power,
                      m_eff=result.m_eff, masked_fraction=result.masked_fraction,
                      chunk_psd=np.stack([chunk.psd for chunk in result.chunks]))
        if options.get("mask") is not None:
            arrays["mask"] = np.asarray(options["mask"], bool)
        row = dict(used_s=float(result.useful_s), rejected_s=float(result.rejected_s),
                   windows=result.count, enbw_hz=self.rows[0].enbw,
                   qualification="Moyenne en puissance linéaire",
                   uncertainty="sigma_FS_Hz sous bruit blanc circulaire et poids fixés",
                   chunks=[dict(number=c.number, quality=c.quality, start_s=c.t0, end_s=c.t1,
                                weight=c.weight, count=c.count) for c in result.chunks])
        return reader.save_analysis(params, row, arrays, parent=parent)


def _save_block(folder, key, seq, cursor, engine, finished, health):
    """The JSON record is committed last. A truncated npz never displaces a good block."""
    path = folder / f"{seq:08d}.npz"
    temp = folder / (uuid4().hex+".tmp")
    data = dict(fft_a=engine.wide.tail, fft_b=engine.narrow.tail,
                sum_psd=engine.total if engine.total is not None else np.empty(0),
                psd=np.stack([s.psd for s in finished]) if finished else np.empty((0,0)))
    for i, stage in enumerate(engine.channel.stages):
        data[f"fir{i}"] = stage.tail
    with temp.open("xb") as file:
        np.savez(file, **data)
        file.flush()
        os.fsync(file.fileno())
    digest = sha256(temp.read_bytes()).hexdigest()
    os.replace(temp, path)
    windows = [[str(r.start), str(r.stop), r.t0, r.t1, r.q, r.gap, r.radius, r.segment]
               for r in finished]
    record = dict(schema="checkpoint/1.0", key=key, cursor=str(cursor), count=engine.count,
                  sum_a=engine.count, sum_a2=engine.count, sequence=seq, windows=windows,
                  sha256=digest, quality=health, radius=engine.channel.radius,
                  next_center=None if engine.channel.next is None else str(engine.channel.next),
                  gap_a=engine.wide.gap, gap_b=engine.narrow.gap)
    publish(path.with_suffix(".json"), record)


def _load_block(folder, seq, key, hz, enbw, engine):
    path = folder / f"{seq:08d}.npz"
    item = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    if (item["schema"] != "checkpoint/1.0" or item["key"] != key or item["sequence"] != seq
            or sha256(path.read_bytes()).hexdigest() != item["sha256"]
            or item["radius"] != engine.channel.radius):
        raise ValueError("État ou empreinte incompatible")
    with np.load(path, allow_pickle=False) as data:
        psd = data["psd"]
        if len(psd) != len(item["windows"]) or len(psd) and psd.shape[1] != len(hz):
            raise ValueError("Fenêtres incompatibles")
        rows = [Spectrum(hz, p, int(a), int(b), t0, t1, enbw, q, gap, radius, seg)
                for p, (a,b,t0,t1,q,gap,radius,seg) in zip(psd, item["windows"])]
        a, b, total = data["fft_a"], data["fft_b"], data["sum_psd"]
        tails = [data[f"fir{i}"] for i in range(len(engine.channel.stages))]
    engine.wide.tail, engine.narrow.tail = a, b
    engine.wide.gap, engine.narrow.gap = item["gap_a"], item["gap_b"]
    engine.total = total if total.size else None
    engine.count = item["count"]
    for stage, tail in zip(engine.channel.stages, tails):
        stage.tail = tail
    engine.channel.next = None if item["next_center"] is None else int(item["next_center"])
    return rows, item["quality"]


def reduce_session(reader: Reader, config: Config, directory, *, chunk_s=60.,
                   interrupt_at=None, block=65536):
    """Resume one contiguous origin/epoch from its last committed chunk.

    The cache stores unweighted window contributions. Masks, weights and exclusions
    produce new analyses without having to discard those original contributions.
    """
    parts = [p for p in reader.parts if p["product"] == "A"]
    if not parts or not math.isfinite(chunk_s) or chunk_s <= 0 or block <= 0:
        raise ValueError("Capture A, taille et cadence positives requises")
    initial = next(reader.frames(block=1))
    start, stop = initial.first, int(parts[-1]["source_end_exclusive"])
    fs = initial.fs
    step = round(chunk_s*fs)
    if step <= 0:
        raise ValueError("Tronçon inférieur à une paire")
    before = start
    for p in parts:
        interval = Range.parse(p)
        if p["segment_id"] != initial.segment or interval.start < before:
            raise ValueError("Séparer les époques ou segments avant la reprise")
        before = interval.stop
    identity = dict(schema="reduction/1.0", session=reader.session, parts=parts,
                    config=asdict(config), chunk_s=chunk_s, block=block)
    key = sha256(json.dumps(identity, sort_keys=True, allow_nan=False).encode()).hexdigest()
    folder = Path(directory)/key
    folder.mkdir(parents=True, exist_ok=True)
    hz, _, _, enbw = config.b.grid(fs/config.factor)
    engine = Engine(config)
    rows, quality, warnings = [], {}, []
    seq, cursor = 0, start
    while cursor < stop:
        index = folder / f"{seq:08d}.json"
        if not index.exists():
            break
        end = min(cursor+step, stop)
        try:
            if int(json.loads(index.read_text(encoding="utf-8"))["cursor"]) != end:
                raise ValueError("Curseur incorrect")
            history, state = _load_block(folder, seq, key, hz, enbw, engine)
        except (OSError, KeyError, ValueError, TypeError) as error:
            warnings.append(f"Reprise avant le bloc {seq} après erreur {error}")
            break
        rows.extend(history)
        quality[seq] = state
        seq, cursor = seq+1, end
    resumed_at = durable = cursor
    if cursor > start:
        engine.last = next(reader.frames(start=cursor-1, stop=cursor), None)
        if engine.last is None:
            engine.reset()
    while cursor < stop:
        end = min(cursor+step, stop)
        limit = end if interrupt_at is None else min(end, interrupt_at)
        if limit <= cursor:
            break
        local = []
        health = {"lost_pairs": 0, "clipped": 0, "gain_db": initial.gain,
                  "pointing": None, "calibration": None, "rf_revision": None, "events": []}
        received = 0
        for frame in reader.frames(start=cursor, stop=limit, block=block):
            if (frame.identity != initial.identity or frame.center != initial.center
                    or frame.fs != fs or frame.gain != initial.gain or frame.origin != initial.origin):
                raise ValueError("Incompatibilité RF, époque ou origine modifiée")
            _, spectra, _ = engine.process(frame)
            if engine.reason:
                raise ValueError(engine.reason)
            local.extend(spectra)
            received += frame.count
            health["clipped"] += engine.quality["clipped"]
            health["rf_revision"] = frame.meta.get("rf_revision")
            for name in ("pointing", "calibration"):
                health[name] = (frame.meta.get("quality") or {}).get(name)
        health["lost_pairs"] = limit-cursor-received
        health["events"] = [dict(type=ev["type"], sample=ev["sample"]) for ev in reader.events
                            if cursor <= int(ev["sample"]) < limit]
        if received == 0 or engine.last.end < limit:
            engine.reset()
        rows.extend(local)
        quality[seq] = health
        cursor = limit
        if limit < end:
            break
        _save_block(folder, key, seq, cursor, engine, local, health)
        durable = cursor
        seq += 1
    return Job(key, resumed_at, cursor, durable, cursor == stop, rows, quality,
               reader.events, warnings, config, chunk_s)
