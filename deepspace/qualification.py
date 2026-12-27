"""AC07, profil fermé du PRD §22. Les résultats se rapportent aux 330 essais seuls."""

from dataclasses import dataclass, replace
from hashlib import sha256
import json
from math import log10, sqrt
from pathlib import Path
import platform
from statistics import NormalDist
from time import perf_counter

import numpy as np

from .model import Frame

FS, N, BATCH = 64, 128, 100
PREFIX = (16, 32)
FREQUENCIES = np.arange(-16, 17) / 2
SLOPES = np.arange(-2, 3) / 100
POINTS = N * PREFIX[-1]
PAIRS = len(FREQUENCIES) * len(SLOPES)
TIME = np.arange(POINTS) / FS
MIXERS = np.exp(-1j * np.pi * SLOPES[:, None] * TIME**2)
BINS = np.rint(FREQUENCIES * N / FS).astype(int) % N
for grid in (FREQUENCIES, SLOPES, TIME, MIXERS, BINS):
    grid.setflags(write=False)
REFERENCE = Path(__file__).resolve().parents[1] / "docs/verification/REFERENCE_AC07.json"
CALIBRATION = 2026122601
VALIDATION = 2026122602
INJECTIONS = ((-12, 2026122603), (-8, 2026122604), (-4, 2026122605), (0, 2026122606))
HELD_OUT = (2026122701, 2026122702)


def inject(frame: Frame, *, frequency_hz, slope_hz_s, cn0_db_hz, noise_psd, phase_rad=0.):
    """Ajouter une porteuse à une copie normalisée. N₀ bilatéral en puissance/Hz.

    Fréquence dans l'axe IQ du flux, définie à frame.origin. Un découpage en
    plusieurs blocs conserve la même phase. Les données d'origine restent intactes.
    """
    if not np.isfinite([frequency_hz, slope_hz_s, cn0_db_hz, noise_psd, phase_rad]).all() or noise_psd <= 0:
        raise ValueError("Injection non finie ou densité de bruit non positive")
    stride = frame.meta.get("stride", 1)
    t = ((frame.first - frame.origin) + stride*np.arange(frame.count)) / (frame.fs*stride)
    if np.max(np.abs(frequency_hz + slope_hz_s * t[[0, -1]])) >= frame.fs/2:
        raise ValueError("Trajectoire hors bande")
    power = noise_psd * 10.**(cn0_db_hz/10.)
    phase = phase_rad + 2*np.pi*np.remainder(t*(frequency_hz + .5*slope_hz_s*t), 1.)
    data = frame.iq + sqrt(power)*np.exp(1j*phase)
    parameters = dict(frequency_hz=frequency_hz, slope_hz_s=slope_hz_s, cn0_db_hz=cn0_db_hz,
                      phase_rad=phase_rad, noise_psd=noise_psd, power=power, provenance="simulation",
                      parent_session=frame.session, parent_source=frame.source, parent_stream=frame.stream,
                      parent_segment=frame.segment, first=str(frame.first), origin=str(frame.origin))
    quality = dict(frame.meta.get("quality", {}), simulated=True)
    metadata = dict(frame.meta, quality=quality, injection=parameters, format="CF32",
                    adapter_version="D13/1")
    return replace(frame, iq=data.astype(np.complex64), source="simulation",
                   session="injection-" + frame.session, meta=metadata)


def scores(iq):
    """Z par observation × durée × pente × fréquence. Bruit blanc unitaire du profil AC07."""
    data = np.asarray(iq, dtype=np.complex128)
    if data.ndim != 2 or data.shape[1] != POINTS or not np.isfinite(data).all():
        raise ValueError("AC07 demande des lignes de 4096 IQ finis")
    result = np.empty((len(data), len(PREFIX), len(SLOPES), len(BINS)))
    for d, mixer in enumerate(MIXERS):
        windows = (data * mixer).reshape(len(data), PREFIX[-1], N)
        transform = np.fft.fft(windows, axis=-1)
        normalized = np.abs(transform[:, :, BINS])**2 / N
        for p, count in enumerate(PREFIX):
            result[:, p, d, :] = (normalized[:, :count].mean(axis=1)-1)*sqrt(count)
    return result


def proportion(k, n):
    """Fréquence brute et intervalle de Wilson bilatéral à 95 %."""
    if not 0 <= k <= n or n <= 0:
        raise ValueError("Effectifs impossibles")
    z = NormalDist().inv_cdf(.975)
    f = k / n
    center = (f + z*z/(2*n)) / (1 + z*z/n)
    radius = z * sqrt(f*(1-f)/n + z*z/(4*n*n)) / (1 + z*z/n)
    return dict(exceedances=int(k), fraction=float(f),
                wilson_95=[max(0., center-radius), min(1., center+radius)])


@dataclass(frozen=True)
class Trials:
    seed: int
    input_sha256: str
    prefixes: np.ndarray
    chosen: np.ndarray
    fixed: np.ndarray
    truth: np.ndarray

    @property
    def maxima(self):
        return self.prefixes.max(axis=1)

    def metadata(self):
        return dict(n=len(self.fixed), seed=self.seed, iq_sha256=self.input_sha256)


def _trials(seed, count, snr_db=None):
    if count <= 0 or count % BATCH:
        raise ValueError("AC07 impose des lots entiers de 100 réalisations")
    rng = np.random.Generator(np.random.PCG64(seed))
    checksum = sha256()
    truth = np.full(count, -1, dtype=np.int64)
    fixed = np.empty(count)
    chosen = np.empty(count, dtype=np.int64)
    prefixes = np.empty((count, len(PREFIX)))
    for first in range(0, count, BATCH):
        span = slice(first, first+BATCH)
        raw = rng.standard_normal((BATCH, POINTS)) + 1j*rng.standard_normal((BATCH, POINTS))
        raw /= np.sqrt(2)
        if snr_db is not None:
            code = rng.integers(0, PAIRS, size=BATCH, dtype=np.int64)
            truth[span] = code
            d, f = np.divmod(code, len(FREQUENCIES))
            phase = TIME * (FREQUENCIES[f, None] + TIME*SLOPES[d, None]/2)
            raw += sqrt(10.**(snr_db/10)/N) * np.exp(2j*np.pi*phase)
        checksum.update(raw.astype("<c16", copy=False))
        z = scores(raw)
        fixed[span] = z[:, 1, 2, 16]  # 64 s, pente nulle, 0 Hz, avant toute sélection
        chosen[span] = z.reshape(BATCH, -1).argmax(axis=1) % PAIRS
        prefixes[span] = z.max(axis=(2, 3))
    return Trials(seed, checksum.hexdigest(), prefixes, chosen, fixed, truth)


def _validation(seed, threshold):
    sample = _trials(seed, 10000)
    maxima = sample.maxima
    n = len(maxima)
    result = proportion(np.count_nonzero(maxima > threshold), n)
    quantiles = [.5, .95, .99, .995]
    return dict(**sample.metadata(), **result, threshold_frozen=threshold,
                upper_bound_le_1pct=result["wilson_95"][1] <= .01,
                fixed_point=proportion(np.count_nonzero(sample.fixed > threshold), n),
                quantiles=quantiles,
                fixed_z=np.quantile(sample.fixed, quantiles, method="higher").tolist(),
                maximum_z=np.quantile(maxima, quantiles, method="higher").tolist())


def _detection(level, seed, threshold):
    sample = _trials(seed, 1000, level)
    hit = sample.maxima > threshold
    correct = sample.chosen == sample.truth
    n = len(hit)
    return dict(**sample.metadata(), snr_bin_db=level, cn0_db_hz=level+10*log10(FS/N),
                triggered=proportion(np.count_nonzero(hit), n),
                triggered_exact_pair=proportion(np.count_nonzero(hit & correct), n),
                by_duration=[dict(seconds=duration*N/FS,
                                  triggered=proportion(np.count_nonzero(sample.prefixes[:, i] > threshold), n))
                             for i, duration in enumerate(PREFIX)])


def compare(report, path=REFERENCE):
    """Comparer seulement après calcul, y compris effectifs et deux bornes par IC."""
    path = Path(path)
    raw = path.read_bytes()
    reference = json.loads(raw)
    differences = []

    def check(expected, observed, name):
        if isinstance(expected, dict):
            for key, value in expected.items():
                check(value, observed.get(key), name + "." + key)
        elif isinstance(expected, list):
            if len(expected) != len(observed):
                differences.append(name)
            else:
                for i, value in enumerate(expected):
                    check(value, observed[i], f"{name}[{i}]")
        elif isinstance(expected, float):
            if not np.isclose(observed, expected, rtol=0, atol=1e-12):
                differences.append(name)
        elif expected != observed:
            differences.append(name)

    for name in ("numpy", "bit_generator", "batch_size", "dtype", "fs_hz", "fft_samples",
                 "overlap", "window", "prefix_frames", "freq_hz", "drift_hz_s", "calibration",
                 "validation", "detection"):
        check(reference[name], report[name], name)
    delta = report["calibration"]["threshold"] - reference["calibration"]["threshold"]
    return dict(file=path.name, sha256=sha256(raw).hexdigest(),
                threshold_delta=delta, differences=differences)


def qualify():
    """Campagne complète. Aucun résultat de validation n'intervient dans le choix du seuil."""
    start = perf_counter()
    calibration = _trials(CALIBRATION, 10000)
    threshold = float(np.quantile(calibration.maxima, .995, method="higher"))
    report = dict(version="1.0", provenance="simulation", profile="PRD 1.0 AC07 only",
                  python=platform.python_version(), platform=platform.platform(), numpy=np.__version__,
                  bit_generator="PCG64", dtype="complex128", batch_size=BATCH, fs_hz=FS, fft_samples=N,
                  window="rectangular", overlap=0, mask=None, prefix_frames=list(PREFIX),
                  freq_hz=FREQUENCIES.tolist(), drift_hz_s=SLOPES.tolist(), hypotheses=PAIRS*len(PREFIX),
                  fixed_point_hz_hz_per_s_frames=[0, 0, 32], confidence="Wilson 95% two-sided",
                  decision="strictly above frozen threshold", order="prefix, slope, frequency, C-order",
                  calibration=dict(**calibration.metadata(), quantile=.995, method="higher",
                                   order_statistic_one_based=9951, threshold=threshold))
    report["validation"] = _validation(VALIDATION, threshold)
    report["new_validations"] = [_validation(seed, threshold) for seed in HELD_OUT]
    report["detection"] = [_detection(level, seed, threshold) for level, seed in INJECTIONS]
    report["comparison"] = compare(report)
    report["passed"] = (not report["comparison"]["differences"] and all(
        item["upper_bound_le_1pct"] for item in [report["validation"], *report["new_validations"]]))
    report["elapsed_s"] = perf_counter()-start
    return report



def chart(report):
    """Courbes de récupération avec second axe linéaire agrandi pour les faibles signaux."""
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="498" viewBox="0 0 1000 498">',
        '<title>AC07 • Probabilité de détection par recherche complète</title>',
        '<desc>Simulation de 1 000 injections par niveau avec intervalles de Wilson à 95 %.</desc>',
        '<rect width="1000" height="498" fill="#071522"/>',
        '<g font-family="Segoe UI, sans-serif" fill="#dceaf4">',
    ]

    def text(x, y, label, size=14, anchor="start", color="#dceaf4"):
        svg.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
                   f'fill="{color}">{label}</text>')

    text(32, 40, "Détection et récupération du couple fréquence–pente", 25)
    text(32, 68, "SIMULATION    /    AC07    •    330 hypothèses    •    1 000 injections par niveau"
         "    •    Intervalles de Wilson à 95 %", color="#a9c0d3")
    traces = [("triggered", "#39d5e4", "Seuil dépassé"),
              ("triggered_exact_pair", "#ffcc78", "Seuil dépassé et couple exact")]
    for i, (_, color, label) in enumerate(traces):
        x = 33 + i*200
        svg.append(f'<path d="M{x},99 h28" stroke="{color}" stroke-width="3"/>')
        text(x+38, 104, label, color=color)
    text(963, 104, "Probabilité (%)", anchor="end", color="#a9c0d3")
    data = report["detection"]
    for left, right, ceiling, step, rows, title in (
            (76, 494, 60, 10, data, "Tous les niveaux"),
            (586, 958, 4, 1, data[:3], "Détail des signaux faibles")):
        text(left, 151, title, size=17)
        bottom = 414
        scale = 240 / ceiling
        for y in range(0, ceiling+1, step):
            py = bottom - y*scale
            svg.append(f'<path d="M{left},{py} H{right}" stroke="#29465d" stroke-width="1"/>')
            text(left-10, py+5, f"{y} %", 13, "end", "#a9c0d3")
        xs = np.linspace(left+20, right-20, len(rows))
        for x, row in zip(xs, rows):
            text(x, bottom+23, str(row["snr_bin_db"]).replace("-", "−"), 14, "middle")
        for i, (name, color, _) in enumerate(traces):
            points = []
            for x, row in zip(xs, rows):
                x = x + (i*2-1)*5
                point = row[name]
                y = bottom - 100*scale*point["fraction"]
                low, high = (bottom - 100*scale*f for f in point["wilson_95"])
                points.append(f"{x},{y}")
                svg.append(f'<path d="M{x-4},{low} h8 m-4,0 V{high} m-4,0 h8" '
                           f'stroke="{color}" stroke-width="1.8" fill="none"/>')
                svg.append(f'<circle cx="{x}" cy="{y}" r="3.5" fill="{color}"/>')
            svg.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="{color}" stroke-width="2"/>')
        text((left+right)/2, 471, "S/B injecté par bin (dB)", 14, "middle", "#a9c0d3")
    return "\n".join(svg + ["</g></svg>"])


if __name__ == "__main__":
    proof = Path("proof")
    proof.mkdir(exist_ok=True)
    evidence = qualify()
    (proof/"ac07.json").write_text(json.dumps(evidence, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    (proof/"ac07.svg").write_text(chart(evidence), encoding="utf-8")
    print("AC07", evidence["comparison"], "durée (s)", evidence["elapsed_s"])
    for row in [evidence["validation"], *evidence["new_validations"]]:
        print(row["seed"], row["exceedances"], "/", row["n"], row["wilson_95"])
    raise SystemExit(0 if evidence["passed"] else 1)
