"""Radiometry on the input branch, before the DSN downconverter."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from hashlib import sha256
import json
import math
from pathlib import Path

import numpy as np
from scipy.optimize import curve_fit

from .dsp import FFT
from .model import Frame
from .storage import publish
from .telemetry import PointingHistory


def _vector(x, shape, dtype=None):
    return np.broadcast_to(np.asarray(x, dtype=dtype), shape)


@dataclass(frozen=True)
class Series:
    """Instant of each integration centre, duration and linear full-scale power."""
    time_s: np.ndarray
    power: np.ndarray
    uncertainty: np.ndarray
    valid: np.ndarray
    seconds: float
    bandwidth_hz: float
    metadata: dict = field(default_factory=dict)

    def __post_init__(self):
        t = np.asarray(self.time_s, float)
        if (t.ndim != 1 or len(t) == 0 or not np.isfinite(t).all() or
                not np.isfinite([self.seconds, self.bandwidth_hz]).all() or
                min(self.seconds, self.bandwidth_hz) <= 0 or
                np.any(np.diff(t) < self.seconds*(1-1.e-6))):
            raise ValueError("Mesures non ordonnées, recouvrantes ou cadence invalide")
        p = _vector(self.power, t.shape, float)
        error = _vector(self.uncertainty, t.shape, float)
        if np.any(error < 0):
            raise ValueError("Incertitude négative")
        keep = _vector(self.valid, t.shape, bool) & np.isfinite(p)
        for key in ("moving", "stabilizing", "clipped"):
            keep &= ~_vector(self.metadata.get(key, False), t.shape, bool)
        keep &= _vector(self.metadata.get("qualified", True), t.shape, bool)
        for key, data in [("time_s", t), ("power", p), ("uncertainty", error), ("valid", keep)]:
            object.__setattr__(self, key, data)


def power_series(frame: Frame, seconds=.1, *, band_hz=None, mask=None):
    """Integrate FFT bins on A. band_hz is one [low, high) pair or a list of pairs.

    Frequencies are IQ offsets. A True channel mask excludes a bin at all times.
    The returned uncertainty is the ideal radiometer estimate for white noise.
    """
    if frame.stream == "B" or frame.meta.get("stride", 1) != 1:
        raise ValueError("Retrouver les IQ A avant décimation")
    if not np.isfinite(seconds) or seconds <= 0:
        raise ValueError("Durée d’intégration invalide")
    n = round(frame.fs*seconds)
    if n < 2 or n > frame.count:
        raise ValueError("Choisir une durée couvrant au moins deux IQ et une fenêtre complète")
    dt = n/frame.fs
    fft = FFT(n, "boxcar")
    hz = fft.grid(frame.fs)[0]
    selected = np.ones(n, bool)
    if band_hz is not None:
        bands = np.atleast_2d(np.asarray(band_hz, float))
        if (bands.ndim != 2 or bands.shape[1] != 2 or not np.isfinite(bands).all()
                or np.any(bands[:, 0] >= bands[:, 1]) or np.any(np.abs(bands) > frame.fs/2)):
            raise ValueError("Bande hors du domaine IQ")
        selected[:] = False
        for low, high in bands:
            selected |= (hz >= low) & (hz < high)
    if mask is not None:
        selected &= ~_vector(mask, (n,), bool)
    if not selected.any():
        raise ValueError("Aucun canal retenu")
    count = frame.count//n
    x = frame.iq[:count*n].reshape(count, n)
    step = max(1, 262144//n)
    power = np.empty(count)
    clipped = np.zeros(count, bool)
    for i in range(0, count, step):
        data = x[i:i+step]
        clipped[i:i+step] = ((abs(data.real) >= 1.) | (abs(data.imag) >= 1.)).any(axis=1)
        if selected.all():
            power[i:i+step] = np.mean(np.abs(data.astype(np.complex128))**2, axis=1)
        else:
            power[i:i+step] = fft.power(data, frame.fs)[:, selected].sum(axis=1)*(frame.fs/n)
    bandwidth = float(selected.sum())*frame.fs/n
    q = frame.meta.get("quality") or {}
    clipped |= _vector(q.get("clipped", False), (count,), bool)
    meta = dict(gain_db=frame.gain, agc=frame.meta.get("agc"), center_hz=frame.center,
                profile=frame.meta.get("rf_revision"), session=frame.session,
                segment=frame.segment, first=str(frame.first), stop=str(frame.first+count*n),
                source=frame.source, temperature_k=frame.meta.get("temperature_k"),
                pointing=q.get("pointing"), clipped=clipped, moving=q.get("moving", False),
                stabilizing=q.get("stabilizing", False), qualified=q.get("qualified", True),
                mask_id=sha256(selected.tobytes()).hexdigest(),
                bins=np.flatnonzero(selected), bins_total=n, fs_hz=frame.fs)
    return Series(frame.t0 + (np.arange(count)+.5)*dt, power, power/math.sqrt(bandwidth*dt),
                  True, dt, bandwidth, meta)


def on_off_on(series: Series, labels):
    """Use labels 1, 0, 1 for the three plateaux and −1 for explicit exclusions."""
    labels = np.asarray(labels)
    if labels.shape != series.time_s.shape or not np.isin(labels, [-1, 0, 1]).all():
        raise ValueError("Marqueurs attendus sur tous les intervalles")
    used = series.valid & (labels >= 0)
    indices = np.flatnonzero(used)
    parts = np.split(indices, np.flatnonzero(np.diff(labels[indices].astype(int)))+1)
    if len(parts) != 3 or [labels[p[0]] for p in parts] != [1, 0, 1]:
        raise ValueError("Séquence ON–OFF–ON incomplète après exclusions")
    settings = {}
    for key in ("gain_db", "agc", "center_hz", "mask_id", "profile", "band_id"):
        actual = _vector(series.metadata.get(key), used.shape, object)[used]
        if np.any(actual != actual[0]) or (key == "agc" and actual[0]):
            raise ValueError(f"Réglage incompatible sur les plateaux · {key}")
        value = actual[0]
        settings[key] = value.item() if isinstance(value, np.generic) else value
    plateaux = []
    for group in parts:
        data = series.power[group]
        if np.any(data < 0.):
            raise ValueError("Puissance négative")
        sd = float(data.std(ddof=1)) if len(group) > 1 else None
        error = sd/math.sqrt(len(group)) if sd is not None else series.uncertainty[group[0]]
        plateaux.append(dict(count=len(group), mid_s=float(series.time_s[group].mean()),
                             power=float(data.mean()), sd=sd,
                             sem=float(error) if np.isfinite(error) else None))
    first, off, last = plateaux
    if off["power"] <= 0:
        raise ValueError("Référence OFF non positive")
    fraction = (off["mid_s"] - first["mid_s"])/(last["mid_s"] - first["mid_s"])
    on = (1-fraction)*first["power"] + fraction*last["power"]
    y = on/off["power"]
    sigma_y = None
    if all(p["sem"] is not None for p in plateaux):
        sigma_y = math.hypot((1-fraction)*first["sem"], fraction*last["sem"],
                             y*off["sem"])/off["power"]
    return dict(y=y, on=on, off=off["power"], excess=y-1, db=10*math.log10(y) if y>0 else None,
                uncertainty=sigma_y, interpolation=fraction, plateaux=plateaux, settings=settings,
                bandwidth_hz=series.bandwidth_hz, used_s=len(indices)*series.seconds,
                excluded_intervals=np.flatnonzero(~used).tolist(),
                gain_verified=settings["gain_db"] is not None and settings["agc"] is False,
                unit="relative")


@dataclass(frozen=True)
class Calibration:
    """Reference level applies only to the same RF chain, gain, band and validity."""
    chain: str
    gain_db: float
    low_hz: float
    high_hz: float
    bandwidth_hz: float
    start_s: float
    stop_s: float
    reference_fs: float
    reference_dbm: float
    uncertainty_db: float
    source: str

    def __post_init__(self):
        values = [self.gain_db, self.low_hz, self.high_hz, self.bandwidth_hz, self.start_s,
                  self.stop_s, self.reference_fs, self.reference_dbm, self.uncertainty_db]
        if (not self.chain or not self.source or not np.isfinite(values).all()
                or self.stop_s <= self.start_s or self.low_hz >= self.high_hz
                or min(self.reference_fs, self.bandwidth_hz) <= 0 or self.uncertainty_db < 0):
            raise ValueError("Référence de niveau invalide")

    def save(self, path):
        publish(path, dict(schema="level/1.0", profile=asdict(self)))

    @classmethod
    def load(cls, path):
        record = json.loads(Path(path).read_text(encoding="utf-8"))
        if record.get("schema") != "level/1.0":
            raise ValueError("Version de calibration incompatible")
        return cls(**record["profile"])


def level(power, bandwidth_hz, *, calibration=None, chain=None, gain_db=None,
          center_hz=None, at_s=None, agc=None):
    """Integrated level and *mean* spectral density on the stated band."""
    if not np.isfinite([power, bandwidth_hz]).all() or power <= 0 or bandwidth_hz <= 0:
        raise ValueError("Puissance et bande positives nécessaires à l’échelle logarithmique")
    value = 10*math.log10(power)
    unit, sigma = "dBFS", None
    c = calibration
    if (c is not None and chain == c.chain and gain_db == c.gain_db and agc is False
            and center_hz is not None and at_s is not None and c.start_s <= at_s < c.stop_s
            and c.bandwidth_hz == bandwidth_hz and center_hz-bandwidth_hz/2 >= c.low_hz
            and center_hz+bandwidth_hz/2 <= c.high_hz):
        value += c.reference_dbm - 10*math.log10(c.reference_fs)
        unit, sigma = "dBm", c.uncertainty_db
    return dict(value=value, unit=unit, density=value-10*math.log10(bandwidth_hz),
                density_unit=unit+"/Hz", uncertainty_db=sigma)


def hot_cold(hot, cold, hot_k, cold_k, *, sigma_hot=0., sigma_cold=0.,
             sigma_hot_k=0., sigma_cold_k=0., enr_db=None, metadata=None):
    """Y-factor and propagation of independent uncertainty contributions."""
    errors = [sigma_hot, sigma_cold, sigma_hot_k, sigma_cold_k]
    if (not np.isfinite([hot, cold, hot_k, cold_k, *errors]).all()
            or min(errors) < 0 or not (hot > cold > 0 and hot_k > cold_k >= 0)
            or (enr_db is not None and not np.isfinite(enr_db))):
        raise ValueError("Charges ou référence dégénérées")
    y = hot/cold
    sigma = math.hypot(sigma_hot, y*sigma_cold)/cold
    if y-1 <= max(3*sigma, 1.e-12):
        raise ValueError("Rapport trop proche de l’unité au regard de son incertitude")
    trx = (hot_k-y*cold_k)/(y-1)
    if trx < 0:
        raise ValueError("Charges incompatibles avec une température de bruit positive")
    statistical = abs(hot_k-cold_k)*sigma/(y-1)**2
    instrumental = math.hypot(sigma_hot_k, y*sigma_cold_k)/(y-1)
    return dict(y=y, trx_k=trx, uncertainty_k=math.hypot(statistical, instrumental),
                measurement_sigma_k=statistical, calibration_sigma_k=instrumental,
                hot=hot, cold=cold, hot_k=hot_k, cold_k=cold_k, enr_db=enr_db,
                sigma_y=sigma, input_uncertainties=errors, metadata=metadata or {})


def stability(series, factors):
    """Allan variance of relative power, using adjacent block means in each valid run."""
    good = series.valid
    if not np.any(good) or np.mean(series.power[good]) <= 0:
        raise ValueError("Puissances insuffisantes pour une stabilité relative")
    relative = series.power/np.mean(series.power[good])-1
    cuts = (~good[:-1]) | (~good[1:]) | ~np.isclose(np.diff(series.time_s), series.seconds,
                                                    rtol=1.e-6, atol=1.e-10)
    runs = [r for r in np.split(np.arange(len(good)), np.flatnonzero(cuts)+1) if good[r[0]]]
    variances, counts, deviations, tau = [], [], [], []
    for m in factors:
        if not isinstance(m, (int, np.integer)) or m < 1:
            raise ValueError("Facteur d’intégration entier positif requis")
        blocks = [relative[r[:len(r)//m*m]].reshape(-1, m).mean(axis=1) for r in runs if len(r) >= m]
        values = np.concatenate(blocks) if blocks else np.array([])
        differences = np.concatenate([np.diff(b) for b in blocks]) if blocks else np.array([])
        variances.append(.5*np.mean(differences**2) if len(differences) else np.nan)
        deviations.append(values.std(ddof=1) if len(values) >= 2 else np.nan)
        counts.append(len(differences))
        tau.append(m*series.seconds)
    tau = np.asarray(tau)
    return dict(tau_s=tau, allan=np.asarray(variances), pairs=np.asarray(counts),
                dispersion=np.asarray(deviations), ideal_sigma=1/np.sqrt(tau*series.bandwidth_hz))


def contamination(scans, sigma=8.):
    """Flag scan-specific departures from the median across aligned passes."""
    y = np.asarray(scans, float)
    if y.ndim != 2 or y.shape[0] < 3 or sigma <= 0 or not np.isfinite(y).all():
        raise ValueError("Trois passages alignés et finis sont nécessaires")
    difference = y - np.median(y, axis=0)
    mad = np.median(np.abs(difference))
    tolerance = max(sigma*1.4826*mad, 64*np.finfo(float).eps*max(1., np.abs(y).max()))
    return np.abs(difference) > tolerance


def _beam(x, height, center, width):
    return height*np.exp(-4*np.log(2.)*((x-center)/width)**2)


def transit(angle_deg, scans, excluded=None, *, off_source=None):
    """Average accepted passes, seed the baseline off-source and fit all five parameters."""
    x = np.asarray(angle_deg, float)
    y = np.atleast_2d(np.asarray(scans, float))
    if (x.ndim != 1 or len(x) < 8 or y.ndim != 2 or y.shape[1] != len(x)
            or not np.isfinite(x).all() or np.any(np.diff(x) <= 0)):
        raise ValueError("Échantillonnage angulaire croissant commun requis")
    good = np.isfinite(y)
    if excluded is not None:
        good &= ~_vector(excluded, y.shape, bool)
    count = good.sum(axis=0)
    mean = np.divide(np.where(good, y, 0.).sum(axis=0), count, out=np.full_like(x, np.nan),
                     where=count > 0)
    kept = count > 0
    outside = np.abs(x - .5*(x[0]+x[-1])) >= .34*np.ptp(x) if off_source is None else off_source
    baseline = kept & _vector(outside, x.shape, bool)
    if kept.sum() < 8 or baseline.sum() < 3:
        raise ValueError("Témoins hors source insuffisants")
    slope, offset = np.polyfit(x[baseline], mean[baseline], 1, w=np.sqrt(count[baseline]))
    excess = mean - (offset+slope*x)
    center = int(np.nanargmax(excess))
    if excess[center] <= 0:
        raise ValueError("Excès positif nécessaire à l’ajustement")

    def model(u, a, b, h, c, w):
        return a+b*u+_beam(u, h, c, w)

    step = np.min(np.diff(x))
    guess = (offset, slope, excess[center], x[center], np.ptp(x)/6)
    bounds = ([-np.inf, -np.inf, 0., x[0], step], [np.inf, np.inf, np.inf, x[-1], np.ptp(x)])
    fitted, covariance = curve_fit(model, x[kept], mean[kept], p0=guess,
                                   sigma=1/np.sqrt(count[kept]), bounds=bounds)
    offset, slope, height, center, width = map(float, fitted)
    _, _, dh, dc, dw = np.sqrt(np.diag(covariance))
    curve = model(x, *fitted)
    residual = mean-curve
    report = dict(height=height, center_deg=center, fwhm_deg=width, sigma_height=float(dh),
                  sigma_center_deg=float(dc), sigma_fwhm_deg=float(dw), offset=offset,
                  slope_per_degree=slope, rms=float(np.sqrt(np.nanmean(residual**2))),
                  excluded=int((~good).sum()), observed_positions=int(kept.sum()))
    data = dict(angle_deg=x, scans=y, transit_mask=~good, combined=mean, visits=count,
                fitted=curve, residual=residual, background=offset+slope*x, covariance=covariance,
                off_source=baseline)
    return report, data


@dataclass(frozen=True)
class Pointing:
    """Dated positions in degrees, in the same time domain as Series.time_s."""
    time_s: np.ndarray
    x_deg: np.ndarray
    y_deg: np.ndarray
    valid: np.ndarray
    generation: np.ndarray | int = 0

    def __post_init__(self):
        t = np.asarray(self.time_s, float)
        if t.ndim != 1 or not t.size or not np.isfinite(t).all() or np.any(np.diff(t) <= 0):
            raise ValueError("Chronologie de pointage non croissante")
        x = _vector(self.x_deg, t.shape, float)
        y = _vector(self.y_deg, t.shape, float)
        good = _vector(self.valid, t.shape, bool) & np.isfinite(x+y)
        for key, data in [("time_s", t), ("x_deg", x), ("y_deg", y), ("valid", good),
                          ("generation", _vector(self.generation, t.shape, int))]:
            object.__setattr__(self, key, data)

    @classmethod
    def from_antrack(cls, series, history: PointingHistory, origin_utc_s, *, stream,
                     target, age_limit_s=1.5):
        """Use measured az/el only. Never substitute target or command coordinates."""
        if origin_utc_s is None or not np.isfinite(origin_utc_s) or age_limit_s <= 0:
            raise ValueError("Origine temporelle qualifiée nécessaire")
        times = series.time_s
        x, y = np.full_like(times, np.nan), np.full_like(times, np.nan)
        generations = np.zeros(len(times), dtype=int)
        for i, t in enumerate(times):
            state = history.at(origin_utc_s+t)
            msg = state["message"]
            if msg is None or msg["stream"] != stream or state["target"] != target:
                continue
            antenna = msg["antenna"]
            a, e = antenna.get("az_deg"), antenna.get("el_deg")
            age = state["age_s"]
            if (a is None or e is None or age is None or age < 0 or
                    age + (antenna.get("age_s") or 0.) > age_limit_s):
                continue
            x[i], y[i] = a, e
            generations[i] = state["generation"]
        return cls(times, x, y, np.isfinite(x+y), generations)

    def coordinates(self, times, max_gap_s):
        if not np.isfinite(max_gap_s) or max_gap_s <= 0:
            raise ValueError("Durée maximale d’interpolation invalide")
        t = self.time_s
        j = np.searchsorted(t, times).clip(0, len(t)-1)
        i = np.where(t[j] == times, j, np.maximum(0, j-1))
        good = ((times >= t[0]) & (times <= t[-1]) & (self.generation[i] == self.generation[j])
                & self.valid[i] & self.valid[j] & (t[j]-t[i] <= max_gap_s))
        x = np.interp(times, t, self.x_deg)
        y = np.interp(times, t, self.y_deg)
        return x, y, good


def map_series(series, pointing, x_edges, y_edges, *, max_gap_s=1.5):
    """Rectangular local projection with counts, duration and standard uncertainty."""
    xe, ye = np.asarray(x_edges, float), np.asarray(y_edges, float)
    for axis in (xe, ye):
        if axis.ndim != 1 or len(axis) < 2 or not np.isfinite(axis).all() or np.any(np.diff(axis) <= 0):
            raise ValueError("Bords de cellules croissants requis")
    x, y, located = pointing.coordinates(series.time_s, max_gap_s)
    i = np.searchsorted(xe, x, side="right")-1
    j = np.searchsorted(ye, y, side="right")-1
    nx, ny = len(xe)-1, len(ye)-1
    keep = located & series.valid & (i >= 0) & (j >= 0) & (i < nx) & (j < ny)
    cell = i[keep] + nx*j[keep]

    def collect(weights=None):
        return np.bincount(cell, weights=weights, minlength=nx*ny).reshape(ny, nx)

    count = collect()
    denominator = np.where(count > 0, count, np.nan)
    mean = collect(series.power[keep])/denominator
    error = np.sqrt(collect(series.uncertainty[keep]**2))/denominator
    residual = series.power[keep] - mean[j[keep], i[keep]]
    sem = np.sqrt(collect(residual**2)/np.where(count > 1, count*(count-1), np.nan))
    return dict(map_x=.5*(xe[1:]+xe[:-1]), map_y=.5*(ye[1:]+ye[:-1]), map_count=count,
                map_power=mean, map_seconds=denominator*series.seconds, map_sigma=np.fmax(sem, error),
                map_mask=count == 0, map_used=keep, pointing_x=x, pointing_y=y)



def reference(seed=2026122695):
    """Fixed simulation profile for AC09 and AC10. No external IQ required."""
    rng = np.random.default_rng(seed)
    t = np.arange(100, dtype=float)+.5
    labels = np.repeat([1, -1, 0, -1, 1], [30, 5, 30, 5, 30])
    levels = np.choose(labels+1, [.9, 1., 1.02])
    z = np.repeat(np.sqrt(.5*levels)*(1+1j), 100)
    frame = Frame(z, 0, 100., 1.42e9, gain=12., meta=dict(agc=False, rf_revision="AC09",
                  quality={"moving": labels < 0}))
    series = power_series(frame, 1.)
    ratio = on_off_on(series, labels)
    temperatures = hot_cold(400., 200., 300., 100., sigma_hot=.2, sigma_cold=.2,
                             sigma_hot_k=.1, sigma_cold_k=.1, metadata={"chain": "AC09",
                             "gain_db": 12., "epoch": "simulation/0", "states": ["hot", "cold"]})
    arrays = dict(time_s=t, labels=labels, power=series.power, valid=series.valid)

    # Same fluctuations and same missing samples for both gain laws.
    times = (np.arange(32768)+.5)*.5
    bandwidth = 10000.
    sigma = 1/math.sqrt(.5*bandwidth)
    power = 1 + rng.normal(0., sigma, len(times))
    good = (times < 4000.) | (times >= 4010.)
    factors = 2**np.arange(12)
    fixed = stability(Series(times, power, sigma, good, .5, bandwidth), factors)
    drifting = power*(1+.25*times/times[-1])
    drift = stability(Series(times, drifting, sigma, good, .5, bandwidth), factors)
    arrays.update(tau_s=fixed["tau_s"], allan_stationary=fixed["allan"], allan_drift=drift["allan"],
                  sigma_stationary=fixed["dispersion"], sigma_drift=drift["dispersion"],
                  ideal_sigma=fixed["ideal_sigma"], allan_pairs=fixed["pairs"],
                  stability_time=times, stability_valid=good, fixed=power, drifting=drifting)

    angle = np.linspace(-3., 3., 601)
    truth = 1.+.001*angle + _beam(angle, .02, .2, 1.)
    scans = np.tile(truth, (3, 1))
    known = np.zeros_like(scans, bool)
    known[1, 315:365] = True
    scans[known] += .04
    detected = contamination(scans)
    ideal, _ = transit(angle, scans, known)
    noisy = scans + rng.normal(0., .0008, scans.shape)
    auto = contamination(noisy)
    estimated, profile = transit(angle, noisy, known)
    clean, clean_data = transit(angle, noisy[[0, 2]])
    arrays.update(profile, transit_detected=auto, transit_ideal=scans,
                  transit_clean=clean_data["combined"])

    # Three samples per observed cell. A masked patch is intentionally unobserved.
    xe, ye = np.linspace(-3.05, 3.05, 62), np.linspace(-2.05, 2.05, 42)
    x, y = np.meshgrid((xe[1:]+xe[:-1])/2, (ye[1:]+ye[:-1])/2)
    x, y = np.repeat(x.ravel(), 3), np.repeat(y.ravel(), 3)
    ts = np.arange(len(x), dtype=float)+.5
    observed = ~((x < -1.5) & (y > 1.0))
    simulated = 1.+_beam(np.hypot(x-.2, y), .02, 0., 1.) + rng.normal(0., .0008, len(x))
    measured = Series(ts, simulated, .0008, observed, 1., 10000.)
    maps = map_series(measured, Pointing(ts, x, y, True), xe, ye)
    arrays.update(maps, map_time=ts, map_raw=simulated)
    report = dict(schema="continuum/1.0", provenance="simulation", seed=seed,
                  simulation_iq_sha256=sha256(z.tobytes()).hexdigest(),
                  scans_sha256=sha256(noisy.tobytes()).hexdigest(),
                  on_off=ratio, calibration=temperatures,
                  transit=dict(ideal=ideal, noisy=estimated, clean=clean,
                               height_injected=.02, center_injected_deg=.2, fwhm_injected_deg=1.,
                               noise_sd=.0008, known=int(known.sum()),
                               ideal_mask_exact=bool(np.array_equal(known, detected)),
                               detected=int((auto & known).sum()), false_flags=int((auto & ~known).sum())),
                  stability=dict(best_tau_s=float(drift["tau_s"][np.nanargmin(drift["allan"])]),
                                 bandwidth_hz=bandwidth, gain_change=.25,
                                 last_allan_ratio=float(drift["allan"][-1]/fixed["allan"][-1])),
                  map=dict(empty=int(maps["map_mask"].sum()), cells=int(maps["map_mask"].size),
                           useful_s=float(np.nansum(maps["map_seconds"]))))
    return report, arrays


if __name__ == "__main__":
    proof = Path("proof")
    proof.mkdir(exist_ok=True)
    data, tables = reference()
    publish(proof/"continuum.json", data)
    np.savez_compressed(proof/"continuum.npz", **tables)
    print(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2))
