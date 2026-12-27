"""Residual search on contiguous corrected IQ. No peak acquisition required.

The generic map, the two-stage search and the PRD's 330-test reference
experiment are different statistics. They never share a decision threshold.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import math
from time import perf_counter

import numpy as np
from scipy import ndimage, signal
from scipy.optimize import linear_sum_assignment

from .dsp import FFT
from .model import Law


def _samples(iq, fs, n):
    x = np.asarray(iq)
    if not np.isfinite(fs) or fs <= 0 or type(n) is not int or n < 2:
        raise ValueError("Débit ou longueur FFT invalide")
    if x.ndim != 1 or x.dtype.kind != "c" or len(x) < n or not np.isfinite(x).all():
        raise ValueError("Au moins une fenêtre contiguë d’IQ complexes finis est requise")
    return x[:len(x)//n*n]


def _grid(slopes, widths, n):
    s = np.asarray(slopes, dtype=float)
    if s.ndim != 1 or not np.isfinite(s).all():
        raise ValueError("Pentes non finies")
    if not widths or any(type(w) is not int or w % 2 != 1 or w < 1 or w > n for w in widths):
        raise ValueError("Largeurs impaires en bins entiers requises")
    return np.unique(np.r_[s, 0.]), np.unique(widths)


def slope_step(fs, n, duration_s):
    if min(fs, n, duration_s) <= 0:
        raise ValueError("Durée ou résolution invalide")
    return fs / (n * duration_s)


def replica(iq, fs, hz, slope=0., *, window="boxcar", t0=0.):
    """C01, direct complex projection normalized to the amplitude of a tone."""
    x = _samples(iq, fs, len(iq))
    t = t0 + np.arange(len(x))/fs
    w = FFT(len(x), window).grid(fs)[1]
    phase = 2*np.pi*(hz*t + slope*t*t*.5)
    return (x*w*np.exp(-1j*phase)).sum()/w.sum()


@dataclass(frozen=True)
class Interference:
    impulsive: np.ndarray
    floor: np.ndarray
    floor_outlier: np.ndarray
    occupancy: np.ndarray
    fixed: np.ndarray

    @property
    def mask(self):
        return (self.impulsive | self.floor_outlier)[:, None] | self.fixed[None, :]


def interference(iq, fs, n, *, impulse_ratio=30., occupancy=.7, line_ratio=12.,
                 floor_ratio=3., protect_hz=0.):
    """D10, suggested exclusions only. Preserve the unmodified path for comparison."""
    x = _samples(iq, fs, n).reshape(-1, n)
    if min(impulse_ratio, line_ratio, floor_ratio) <= 1 or not 0 < occupancy <= 1:
        raise ValueError("Rapports de puissance > 1 et occupation dans ]0, 1] requis")
    fft = FFT(n, "boxcar")
    hz = fft.grid(fs)[0]
    p = fft.power(x, fs)
    floor = np.median(p, axis=1)
    typical = np.median(floor)
    high = floor > typical * floor_ratio
    high |= floor * floor_ratio < typical
    time_power = np.abs(x)**2
    impulses = time_power.max(axis=1) > impulse_ratio*np.median(time_power, axis=1)
    occupied = np.mean(p > line_ratio*floor[:, None], axis=0)
    fixed = occupied >= occupancy
    if protect_hz is not None:
        fixed &= np.abs(hz - protect_hz) > fs / (2*n)
    return Interference(impulses, floor, high, occupied, fixed)


def _windows(x, fs, fft, slope, t0, excluded):
    """Reject the whole FFT at time masks. Follow fixed IF masks during derotation."""
    n = fft.n
    chunk = max(1, 262144//n)
    for begin in range(0, len(x)//n, chunk):
        data = x[begin*n:(begin+chunk)*n]
        if slope:
            t = t0 + (begin*n + np.arange(len(data)))/fs
            data = Law(slope=slope).mix(data, t)
        p = fft.power(data.reshape(-1, n), fs)
        if excluded is not None:
            mask = excluded[begin:begin+len(p)]
            if slope:
                offset = (t0 + (begin + np.arange(len(p)) + .5)*n/fs)*slope*n/fs
                lo = np.floor(offset).astype(int)[:, None] + np.arange(n)
                hi = np.ceil(offset).astype(int)[:, None] + np.arange(n)
                lower = np.take_along_axis(mask, lo.clip(0, n-1), axis=1)
                upper = np.take_along_axis(mask, hi.clip(0, n-1), axis=1)
                mask = lower | upper | (lo < 0) | (hi >= n)
            p[mask] = np.nan
        yield p


def _cumulate(x, fs, fft, slope, t0, excluded):
    n = fft.n
    total = np.zeros(n)
    count = np.zeros(n, dtype=np.int64)
    for p in _windows(x, fs, fft, slope, t0, excluded):
        count += np.isfinite(p).sum(axis=0)
        total += np.nansum(p, axis=0)
    mean = np.divide(total, count, out=np.full(n, np.nan), where=count > 0)
    return mean, count


def _sum_band(x, half):
    padded = np.pad(x, (half+1, half)).cumsum()
    return padded[2*half+1:] - padded[:-2*half-1]


def _controls(psd, radius):
    """Guard all bright lines plus their immediate leakage lobes."""
    if not np.isfinite(psd).any():
        return np.zeros(len(psd), dtype=bool)
    strong = psd > 6*np.nanmedian(psd)
    return np.isfinite(psd) & ~ndimage.maximum_filter1d(strong, size=2*radius+1)


def _background(psd, good, guard):
    """Arithmetic PSD mean outside a guard region in adjacent spectral bands."""
    values = np.where(good, psd, 0.)
    total = _sum_band(values, guard+32) - _sum_band(values, guard)
    bins = _sum_band(good.astype(int), guard+32) - _sum_band(good.astype(int), guard)
    return np.divide(total, bins, out=np.full_like(psd, np.nan), where=bins >= 8)


def _scores(psd, count, widths, win, known):
    """Score widths in linear units, accounting for the taper's bin covariance."""
    result = np.full((len(widths), len(psd)), np.nan)
    guard = 3 + int(widths[-1])//2
    good = _controls(psd, guard)
    background = _background(psd, good, guard)
    if known is not None:
        background.fill(known)
    # A missing local floor can still give a descriptive maximum, never a C/N0.
    scale = np.nanmean(psd) if np.isfinite(psd).any() else 0.
    denom = np.where(background > 0., background, max(float(scale), 1.e-300))
    corr = np.abs(np.fft.fft(win**2)/np.sum(win**2))**2
    for i, width in enumerate(widths):
        integral = _sum_band(np.nan_to_num(psd), width//2)
        m = ndimage.minimum_filter1d(count, size=int(width), mode="constant", cval=0)
        variance = width + 2*np.sum((width - np.arange(1, width))*corr[1:width])
        result[i] = np.where(m > 0, (integral/denom - width)*np.sqrt(m/variance), np.nan)
    return result, good


def _measurement(x, fs, fft, slope, t0, mask, k, width, controls, known):
    n, df = fft.n, fs/fft.n
    distance = np.abs(np.arange(n) - k)
    signal_bins = distance <= width//2
    reference = controls & (distance > width//2 + 3) & (distance <= width//2 + 35)
    left, right = int(reference[:k].sum()), int(reference[k:].sum())
    result = dict(cn0_db_hz=None, snr_db=None, noise_psd=None, bandwidth_hz=float(width*df),
                  net_power=None, uncertainty=None, controls=[left, right], windows=0,
                  estimator="known" if known else "arithmetic_sidebands",
                  uncertainty_unit="FS, erreur type sur fenêtres non recouvrantes",
                  qualification="témoins insuffisants", global_p=None)
    if known is None and min(left, right) < 4:
        return result
    net, estimates = [], []
    for p in _windows(x, fs, fft, slope, t0, mask):
        band = p[:, signal_bins].sum(axis=1)
        if known is None:
            side = p[:, reference]
            count = np.isfinite(side).sum(axis=1)
            noise = np.divide(np.nansum(side, axis=1), count, out=np.full(len(p), np.nan),
                              where=count >= 8)
        else:
            noise = np.full(len(p), known)
        keep = np.isfinite(band) & np.isfinite(noise)
        estimates.append(noise[keep])
        net.append((band[keep] - width*noise[keep])*df)
    powers = np.concatenate(net)
    if not len(powers):
        return result
    noise = float(np.mean(np.concatenate(estimates)))
    carrier = float(powers.mean())
    result.update(windows=len(powers), noise_psd=noise, net_power=carrier,
                  qualification="estimation locale, sélection non qualifiée")
    if len(powers) >= 2:
        result["uncertainty"] = float(powers.std(ddof=1)/math.sqrt(len(powers)))
    if carrier > 0 and noise > 0:
        cn = 10*math.log10(carrier/noise)
        result.update(cn0_db_hz=cn, snr_db=cn - 10*math.log10(width*df))
    return result


@dataclass(frozen=True)
class SearchMap:
    hz: np.ndarray
    slopes: np.ndarray
    power: np.ndarray
    score: np.ndarray
    best_hz: float
    best_slope: float
    best_score: float
    width: int
    enbw: float
    measurement: dict
    count: np.ndarray
    elapsed_s: float
    widths: np.ndarray
    scores_by_width: np.ndarray
    tests: int
    fft_cost: int
    recommended_step: float


def search(iq, fs, n, slopes, *, span_hz=None, window="boxcar", widths=(1,),
           mask=None, t0=0., noise_psd=None):
    """F04 / D07 / D09. Search residual frequency at t=0 and slope in Hz/s.

    mask=True excludes a source spectrogram cell before the slope correction.
    A nonzero t0 specifies the timestamp of the excerpt's first sample.
    Provide a known noise_psd only with an independent, applicable measurement.
    """
    tic = perf_counter()
    x = _samples(iq, fs, n)
    grid, widths = _grid(slopes, tuple(widths), n)
    if not np.isfinite(t0) or (span_hz is not None and (not np.isfinite(span_hz) or span_hz < 0)):
        raise ValueError("Époque ou plage invalide")
    if noise_psd is not None and (noise_psd <= 0 or not np.isfinite(noise_psd)):
        raise ValueError("Densité de bruit invalide")
    if mask is not None:
        mask = np.broadcast_to(np.asarray(mask, dtype=bool), (len(x)//n, n))
    fft = FFT(n, window)
    axis, win, _, enbw = fft.grid(fs)
    selected = np.abs(axis) <= (span_hz if span_hz is not None else fs/2)
    hz = axis[selected]
    if len(grid)*len(hz)*len(widths) > 8_000_000:
        raise ValueError("Carte trop grande, réduire la grille")
    power = np.empty((len(grid), len(hz)))
    count = np.empty_like(power, dtype=np.int64)
    scores = np.empty((len(grid), len(widths), len(hz)))
    best, controls = -np.inf, None
    for i, slope in enumerate(grid):
        psd, counts = _cumulate(x, fs, fft, slope, t0, mask)
        # Exclude trajectories leaving the received Nyquist interval.
        for t in (t0, t0 + (len(x)-1)/fs):
            shifted = axis + slope*t
            invalid = (shifted < -fs/2) | (shifted >= fs/2)
            psd[invalid], counts[invalid] = np.nan, 0
        all_scores, usable = _scores(psd, counts, widths, win, noise_psd)
        power[i], count[i], scores[i] = psd[selected], counts[selected], all_scores[:, selected]
        maximum = float(np.max(scores[i], initial=-np.inf, where=np.isfinite(scores[i])))
        if maximum > best:
            best, controls = maximum, usable
    if controls is None:
        raise ValueError("Aucune hypothèse avec des données valides")
    i, j, k = np.unravel_index(np.nanargmax(scores), scores.shape)
    width = int(widths[j])
    measurement = _measurement(x, fs, fft, grid[i], t0, mask, np.flatnonzero(selected)[k],
                               width, controls, noise_psd)
    measurement.update(frequency_hz=float(hz[k]), slope_hz_s=float(grid[i]),
                       bin_hz=fs/n, peak_psd=float(power[i, k]), score_local=best,
                       window=window, t0_s=t0, used_s=measurement["windows"]*n/fs)
    return SearchMap(hz, grid, power, np.fmax.reduce(scores, axis=1), float(hz[k]),
                     float(grid[i]), best, width, float(enbw), measurement, count,
                     perf_counter()-tic, widths, scores, int(np.isfinite(scores).sum()),
                     int((len(grid)+1)*len(x)//n), slope_step(fs, n, len(x)/fs))


@dataclass(frozen=True)
class MultiPlan:
    fs: float = 32.
    samples: int = 512
    sizes: tuple = (32, 64)
    slopes: tuple = (-.03, 0., .03)
    widths: tuple = (1, 3)
    span_hz: float = 4.
    noise_power: float = 1.

    def __post_init__(self):
        if (len(set(self.sizes)) < 2 or not self.slopes or 0. not in self.slopes or
                len(set(self.slopes)) < 2 or self.noise_power <= 0 or self.fs <= 0 or
                self.span_hz <= 0 or not np.isfinite([self.fs, self.span_hz, self.noise_power]).all()):
            raise ValueError("Grille multi-résolution incorrecte")
        for n in self.sizes:
            if type(n) is not int or n < 4 or self.samples < n or self.samples % n:
                raise ValueError("Un nombre entier de fenêtres doit couvrir l’extrait")
            slopes, widths = _grid(self.slopes, self.widths, n)
            guard = max(abs(slopes))*self.samples/self.fs + widths[-1]*self.fs/(2*n)
            if self.span_hz+guard >= self.fs/2:
                raise ValueError("Trajectoire hors bande")


@dataclass(frozen=True)
class Resolution:
    n: int
    hz: np.ndarray
    slopes: np.ndarray
    widths: np.ndarray
    coarse: np.ndarray
    fine_hz: np.ndarray
    fine_slopes: np.ndarray
    fine_width: int
    fine: np.ndarray


def _two_stage(iq, plan, keep_maps=False):
    """Identical candidate selection for both the experiment and the noise runs."""
    batch = len(iq)
    b = np.arange(batch)
    t = np.arange(plan.samples) / plan.fs
    grids = []
    maxima = np.full(batch, -np.inf)
    fixed = None
    best = None
    for n in plan.sizes:
        slopes, widths = _grid(plan.slopes, plan.widths, n)
        m = plan.samples // n
        df = plan.fs/n
        extent = math.floor(plan.span_hz / df)
        hz = np.arange(-extent, extent+1)*df
        p = np.abs(np.fft.fft(iq.reshape(batch, m, n)))**2 / (n*plan.noise_power)
        if fixed is None:
            fixed = (p[:, :, 0].mean(axis=-1)-1)*math.sqrt(m)
        # Compute mean along each discrete track. The FFT sign orders are kept unshifted.
        centers = (np.arange(m)+.5)*n/plan.fs
        path = np.rint((slopes[:, None, None]*centers[:, None]+hz)/df).astype(int)
        tracks = p[:, np.arange(m)[:, None], path % n].mean(axis=2)
        coarse = np.empty((batch, len(slopes), len(hz), len(widths)))
        for j, width in enumerate(widths):
            total = tracks.copy()
            for step in range(1, width//2 + 1):
                for offset in (-step, step):
                    total += p[:, np.arange(m)[:, None], (path+offset) % n].mean(axis=2)
            coarse[..., j] = (total-width)*math.sqrt(m/width)
        win = np.argmax(coarse.reshape(batch, -1), axis=1)
        si, fi, wi = np.unravel_index(win, coarse.shape[1:])
        cmax = coarse[b, si, fi, wi]
        # Revisit the single best track of each resolution with 3 × 3 phase laws.
        d = np.array([-1., 0., 1.])
        fq = hz[fi, None] + d*(df/2)
        rates = slopes[si, None] + d*(np.diff(slopes).min()/2)
        valid = ((np.abs(fq[:, None, :]) <= plan.span_hz) &
                 (rates[:, :, None] >= slopes[0]) & (rates[:, :, None] <= slopes[-1]))
        cycles = (fq[:, None, :, None] + .5*rates[:, :, None, None]*t)*t
        z = iq[:, None, None, :]*np.exp(-2j*np.pi*cycles)
        response = np.abs(np.fft.fft(z.reshape(batch, 3, 3, m, n)))**2 / (n*plan.noise_power)
        mean = response.mean(axis=-2)
        fine = np.full((batch, 3, 3), -np.inf)
        for j, width in enumerate(widths):
            selected = wi == j
            if selected.any():
                bins = np.arange(-(width//2), width//2+1)
                fine[selected] = (mean[selected][..., bins].sum(axis=-1) - width)*math.sqrt(m/width)
        fine[~valid] = -np.inf
        ri, rj = np.unravel_index(np.argmax(fine.reshape(batch, -1), axis=1), (3, 3))
        fmax = fine[b, ri, rj]
        # The global test includes all inspected coarse and adaptive refined scores.
        if keep_maps:
            grids.append(Resolution(n, hz, slopes, widths, coarse[0], fq[0], rates[0],
                                    int(widths[wi[0]]), fine[0]))
            if max(cmax[0], fmax[0]) > maxima[0]:
                refined = fmax[0] >= cmax[0]
                best = dict(n=n, width=int(widths[wi[0]]),
                            hz=float(fq[0, rj[0]] if refined else hz[fi[0]]),
                            slope=float(rates[0, ri[0]] if refined else slopes[si[0]]),
                            stage="fine" if refined else "coarse")
        maxima = np.maximum(maxima, np.maximum(cmax, fmax))
    return maxima, fixed, best, grids


def multiresolution(iq, plan=MultiPlan()):
    """D11 · Two-stage search with known white-noise power, independent of AC07."""
    started = perf_counter()
    if len(iq) != plan.samples:
        raise ValueError("Plan et taille d’observation incompatibles")
    x = _samples(iq, plan.fs, plan.samples).astype(np.complex128)
    maxima, fixed, best, grids = _two_stage(x[None, :], plan, True)
    best.update(score=float(maxima[0]), fixed_score=float(fixed[0]),
                tested=sum(g.coarse.size + int(np.isfinite(g.fine).sum()) for g in grids),
                fft_count=sum(10*(plan.samples//g.n) for g in grids),
                elapsed_s=perf_counter()-started, plan=asdict(plan))
    return best, grids


def qualify_multires(plan=MultiPlan(), trials=10000, seeds=(2026122691, 2026122692), batch=100):
    """Single maximum per draw. Calibrate first. Do not select on validation."""
    from .qualification import proportion

    if seeds[0] == seeds[1] or trials <= 0 or batch <= 0:
        raise ValueError("Utiliser deux graines disjointes et des effectifs positifs")
    rng_info = []
    started = perf_counter()

    def noise_runs(seed):
        rng = np.random.Generator(np.random.PCG64(seed))
        digest = sha256()
        results = []
        for i in range(0, trials, batch):
            dims = (min(batch, trials-i), plan.samples)
            x = (rng.standard_normal(dims)+1j*rng.standard_normal(dims))*math.sqrt(plan.noise_power/2)
            digest.update(x.tobytes())
            maxima, fixed, _, _ = _two_stage(x, plan)
            results.append((maxima, fixed))
        rng_info.append(dict(seed=seed, n=trials, input_sha256=digest.hexdigest()))
        return np.hstack(results)

    calibration, local = noise_runs(seeds[0])
    threshold = float(np.quantile(calibration, .995, method="higher"))
    validation, fixed = noise_runs(seeds[1])
    validation_rate = proportion(np.count_nonzero(validation > threshold), trials)
    report = dict(plan=asdict(plan), noise="PCG64 complex circular white", batch=batch,
                  runs=rng_info, quantile=.995, method="higher", threshold=threshold,
                  decision="strictly greater", validation=validation_rate,
                  fixed_q995=float(np.quantile(local, .995, method="higher")),
                  fixed_above_global=proportion(np.count_nonzero(fixed > threshold), trials),
                  scope="D11 only, no mask, boxcar, zero overlap, full IQ frame",
                  upper_limit_met=bool(validation_rate["wilson_95"][1] <= .01),
                  elapsed_s=perf_counter()-started)
    return report, dict(calibration=calibration, validation=validation, fixed=fixed, local=local)



@dataclass(frozen=True)
class SpectrumShift:
    hz: float
    correlation: float
    width_hz: float
    ambiguous: bool
    lags_hz: np.ndarray
    coefficients: np.ndarray
    pairs: np.ndarray


def spectral_shift(reference, observed, df, *, mask_ref=None, mask_obs=None, max_bins=None):
    """C02, per-lag Pearson coefficient using common valid cells. Positive = upward."""
    x = np.asarray(reference, float)
    y = np.asarray(observed, float)
    if x.ndim != 1 or x.shape != y.shape or len(x) < 8 or not np.isfinite(df) or df <= 0:
        raise ValueError("Spectres sans grille commune")
    m = len(x)
    limit = min(m//2, max_bins if max_bins is not None else m//2)
    if not isinstance(limit, int) or limit < 1:
        raise ValueError("Étendue de translation invalide")
    a, b = np.isfinite(x), np.isfinite(y)
    if mask_ref is not None:
        a &= ~np.asarray(mask_ref, bool)
    if mask_obs is not None:
        b &= ~np.asarray(mask_obs, bool)
    x = np.where(a, x, 0.)
    y = np.where(b, y, 0.)
    a, b = a.astype(float), b.astype(float)

    def corr(u, v):
        return signal.correlate(u, v)[m-1-limit:m+limit]

    pairs = np.rint(corr(b, a)).astype(int)
    divisor = np.maximum(1, pairs)
    sx, sy = corr(b, x), corr(y, a)
    cov = corr(y, x)-sx*sy/divisor
    vx = np.maximum(0., corr(b, x*x) - sx*sx/divisor)
    vy = np.maximum(0., corr(y*y, a) - sy*sy/divisor)
    std = np.sqrt(vx*vy)
    valid = (pairs >= max(6, m//4)) & (std > 0.)
    if not valid.any():
        raise ValueError("Recouvrement ou structure spectrale insuffisants")
    coef = np.divide(cov, std, out=np.full_like(std, np.nan), where=valid).clip(-1., 1.)
    lags = np.arange(-limit, limit+1)*df
    k = int(np.nanargmax(coef))
    top = coef[k]
    lo = hi = k
    while lo > 0 and coef[lo-1] >= .5*top:
        lo -= 1
    while hi+1 < len(coef) and coef[hi+1] >= .5*top:
        hi += 1
    other = np.r_[coef[:lo], coef[hi+1:]]
    uncertain = k in (0, len(coef)-1) or top < .5 or np.any(other >= top-.02)
    return SpectrumShift(float(lags[k]), float(top), (hi-lo+1)*df, bool(uncertain), lags, coef, pairs)


@dataclass(frozen=True)
class Track:
    identifier: int
    hz: float
    drift: float
    width: float
    power: float | None
    status: str
    missed: int = 0


class Tracker:
    """D08 only. Predicted frequency determines identity, never amplitude order."""
    def __init__(self, gate_hz, max_missed=2):
        if not math.isfinite(gate_hz) or gate_hz <= 0 or max_missed < 0:
            raise ValueError("Porte d’association ou délai de perte invalide")
        self.gate, self.max_missed = gate_hz, max_missed
        self.last = None
        self.sequence = 0
        self.active = []

    def step(self, t, hz, psd, threshold):
        hz, psd = np.asarray(hz), np.asarray(psd)
        if (not np.isfinite(t) or (self.last is not None and t <= self.last) or
                len(hz) < 3 or hz.shape != psd.shape or not np.isfinite(hz+psd).all()):
            raise ValueError("Spectre daté invalide ou temps non croissant")
        df = hz[1]-hz[0]
        if df <= 0 or not np.allclose(np.diff(hz), df):
            raise ValueError("Grille régulière croissante requise")
        dt = 0. if self.last is None else t-self.last
        peaks, attrs = signal.find_peaks(psd, height=threshold, width=(None, None))
        low, top, high = psd[peaks-1], psd[peaks], psd[peaks+1]
        denom = low - 2*top + high
        frac = np.divide(.5*(low-high), denom, out=np.zeros(len(peaks)), where=denom != 0)
        observed = hz[peaks]+df*frac.clip(-.5, .5)
        widths = df*attrs["widths"]
        predictions = np.asarray([p.hz + p.drift*dt for p in self.active])
        cost = np.abs(predictions[:, None]-observed)
        pairs = linear_sum_assignment(np.where(cost <= self.gate, cost, 1.e15))
        assigned = {i: j for i, j in zip(*pairs) if cost[i, j] <= self.gate}
        used = set(assigned.values())
        tracks = []
        for i, track in enumerate(self.active):
            near = np.abs(predictions - predictions[i]) <= df
            competing = len(observed) and np.any(cost[i] <= self.gate)
            if np.count_nonzero(near) >= 2 and competing:
                tracks.append(Track(track.identifier, predictions[i], track.drift,
                                    track.width, None, "ambiguïté"))
            elif i not in assigned:
                missed = track.missed + 1
                state = "perte" if missed > self.max_missed else "recherche"
                tracks.append(Track(track.identifier, predictions[i], track.drift,
                                    track.width, None, state, missed))
            else:
                j = assigned[i]
                drift = (observed[j]-track.hz)/dt
                tracks.append(Track(track.identifier, observed[j], drift, widths[j], top[j], "suivi"))
        for j in range(len(peaks)):
            if j not in used:
                self.sequence += 1
                tracks.append(Track(self.sequence, observed[j], 0., widths[j], top[j], "acquisition"))
        self.active = [p for p in tracks if p.status != "perte"]
        self.last = t
        return tracks


if __name__ == "__main__":
    import json
    from pathlib import Path
    proof = Path("proof")
    proof.mkdir(exist_ok=True)
    evidence, arrays = qualify_multires()
    (proof/"d11.json").write_text(json.dumps(evidence, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    np.savez_compressed(proof/"d11.npz", **arrays)
    print(evidence)
    raise SystemExit(0 if evidence["upper_limit_met"] else 1)
