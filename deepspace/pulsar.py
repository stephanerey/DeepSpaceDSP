"""Known-pulsar incoherent dedispersion and phase folding in bounded time blocks."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import math

import numpy as np
from scipy.sparse import csr_matrix

from .filterbank import Series


@dataclass(frozen=True)
class Model:
    period_s: float
    dm: float
    pdot: float = 0.
    phase0: float | None = None
    frame: str = "relative"
    name: str | None = None
    site: str | None = None
    position: str | None = None
    epoch_mjd: float | None = None
    valid_mjd: tuple[float,float] | None = None
    provenance: str | None = None
    phase_reference_mhz: float | None = None
    catalog_sha256: str | None = None
    synthetic: bool = False

    def __post_init__(self):
        if self.frame not in ("relative","topocentric"):
            raise ValueError("Prédiction topocentrique requise, période barycentrique non convertie")
        if self.phase0 is None:
            if self.frame == "topocentric":
                raise ValueError("Origine de phase explicite requise à l’époque de site")
            object.__setattr__(self, "phase0", 0.)
        if (not all(_number(x) for x in (self.period_s, self.dm, self.pdot, self.phase0))
                or self.period_s <= 0 or self.dm < 0
                or type(self.synthetic) is not bool):
            raise ValueError("Période, dérivée, phase ou dispersion invalide")
        if self.phase_reference_mhz is not None and (
                not _number(self.phase_reference_mhz) or self.phase_reference_mhz <= 0):
            raise ValueError("Référence de phase en MHz invalide")
        if self.frame == "relative":
            if self.epoch_mjd is not None or self.valid_mjd is not None or self.catalog_sha256:
                raise ValueError("Une phase relative ne qualifie pas une époque de site")
            return
        if (not all(isinstance(s, str) and s.strip() for s in
                    (self.site, self.position, self.name, self.provenance))
                or not _number(self.epoch_mjd)
                or not isinstance(self.valid_mjd, (tuple,list)) or len(self.valid_mjd) != 2
                or not all(_number(x) for x in self.valid_mjd)
                or not 0 < self.valid_mjd[0] <= self.epoch_mjd < self.valid_mjd[1]
                or not 0 <= self.phase0 < 1):
            raise ValueError("Modèle de site incomplet ou origine de phase hors de [0, 1[")
        object.__setattr__(self, "valid_mjd", tuple(self.valid_mjd))
        for date in self.valid_mjd:
            p = self.period_s + self.pdot * ((date-self.epoch_mjd)*86400.)
            if not math.isfinite(p) or p <= 0:
                raise ValueError("Période apparente non positive dans le domaine du modèle")

    def elapsed(self, time_s, *, mjd=None, site=None):
        """Seconds since the given epoch. Keep short offsets out of the MJD sum."""
        t = np.asarray(time_s, dtype=float)
        if not t.size or not np.isfinite(t).all():
            raise ValueError("Instants invalides")
        if self.frame == "topocentric":
            if not _number(mjd) or site != self.site:
                raise ValueError("Date absolue et site du modèle requis")
            if (t.min() < (self.valid_mjd[0]-mjd)*86400.
                    or t.max() >= (self.valid_mjd[1]-mjd)*86400.):
                raise ValueError("Prédiction périmée ou hors validité")
            t = t + (mjd-self.epoch_mjd)*86400.
        return t

    def period_at(self, time_s, *, mjd=None, site=None):
        t = self.elapsed(time_s, mjd=mjd, site=site)
        p = self.period_s + self.pdot*t
        if np.any(p <= 0.) or not np.isfinite(p).all():
            raise ValueError("Période hors domaine")
        return p

    def rotations(self, time_s, *, mjd=None, site=None):
        """Continuous turn count from the reference epoch, with a linear period law."""
        t = self.elapsed(time_s, mjd=mjd, site=site)
        if np.any(self.period_s+self.pdot*t <= 0.):
            raise ValueError("Période hors domaine")
        turns = self.phase0 + (np.log1p(t*self.pdot/self.period_s)/self.pdot
                               if self.pdot else t/self.period_s)
        if not np.isfinite(turns).all():
            raise ValueError("Phase non finie")
        return turns

    def delay_s(self, series):
        """Arrival delay at the top channel relative to the phase ephemeris."""
        meta = series.meta
        if any(source.get(flag) for source in (meta, meta.get("sigproc") or {})
               for flag in ("barycentric", "pulsarcentric")):
            raise ValueError("Horloge déjà corrigée, série topocentrique requise")
        if self.frame == "relative":
            return 0.
        if self.synthetic and not (series.source == "simulation" or meta.get("simulated") is True
                                   or meta.get("provenance") == "simulation"):
            raise ValueError("Modèle synthétique réservé aux données simulées")
        if (not _number(series.mjd) or series.mjd <= 0
                or meta.get("time_domain") != "utc_qualified"):
            raise ValueError("MJD UTC du premier centre non qualifié")
        if self.phase_reference_mhz is None:
            raise ValueError("Fréquence de référence de la phase requise")
        clock_error = meta.get("uncertainty_s")
        if clock_error is not None and (not _number(clock_error) or clock_error < 0):
            raise ValueError("Incertitude UTC invalide")
        error = clock_error or 0.
        f = float(series.frequency_mhz.max())
        delta = 4148.808*self.dm*(1/f**2 - 1/self.phase_reference_mhz**2)
        last = (len(series.power)-1)*series.dt_s
        # Both reception times and times referred to the phase model must fit.
        self.elapsed([min(0., -delta)-error, last+max(0., -delta)+error],
                     mjd=series.mjd, site=meta.get("site"))
        return delta


def _number(value):
    return (not isinstance(value, (bool, np.bool_)) and
            isinstance(value, (float, int, np.integer, np.floating)) and math.isfinite(value))


def delays(frequency_mhz, dm):
    f = np.asarray(frequency_mhz, float)
    if not np.isfinite(f).all() or np.any(f<=0) or not np.isfinite(dm) or dm<0:
        raise ValueError("Fréquence ou dispersion hors domaine")
    return 4148.808*dm*(1/(f*f)-1/f.max()**2)


def smear_ms(frequency_mhz, dm):
    f = np.asarray(frequency_mhz, float)
    half = abs(np.gradient(f))/2
    if np.any(f-half<=0):
        raise ValueError("Fréquences non physiques")
    return 4_148_808*dm*((f-half)**-2-(f+half)**-2)


def dedisperse(series: Series, dm, count=None):
    """Advance low-frequency samples. No cyclic shift, keep invalid edges masked."""
    if series.meta.get("dedispersed_dm") is not None:
        raise ValueError("Dédispersion déjà appliquée")
    n = len(series.power)
    count = n if count is None else count
    if not 0 < count <= n:
        raise ValueError("Bloc trop court")
    delay = delays(series.frequency_mhz,dm)
    shifts = np.floor(delay/series.dt_s+.5).astype(np.int64)
    power = np.zeros_like(series.power[:count])
    weights = np.zeros_like(series.weights[:count])
    # Channels are monotone, so equal integer delays form contiguous runs.
    cuts = np.r_[0,np.flatnonzero(np.diff(shifts))+1,len(shifts)]
    for left,right in zip(cuts[:-1],cuts[1:]):
        d = shifts[left]
        valid = min(count,n-d)
        if valid>0:
            power[:valid,left:right] = series.power[d:d+valid,left:right]
            weights[:valid,left:right] = series.weights[d:d+valid,left:right]
    return replace(series,power=power,weights=weights,
                   meta=dict(series.meta,dedispersed_dm=float(dm),reference_mhz=float(series.frequency_mhz.max()),
                             rounding="nearest_half_up", shifts=shifts.tolist()))


def detect_channels(power, threshold=8.):
    """Flag high-median-power outliers. Estimate using a known, preselected block."""
    centers = np.median(power,axis=0)
    baseline = np.median(centers)
    mad = np.median(abs(centers-baseline))
    return centers > baseline + threshold*max(1.4826*mad, np.finfo(float).eps*max(1.,abs(baseline)))


def _mean(values, weights):
    return np.divide(values, weights, out=np.full_like(values,np.nan,dtype=float), where=weights>0)


def _hist(ticks, data, size):
    return np.bincount(ticks,weights=data,minlength=size)


class _Fold:
    """Independent weighted accumulators for time, frequency, and the two halves."""

    def __init__(self, model, series, count, bins, subints):
        if not isinstance(model, Model):
            raise ValueError("Modèle de phase requis")
        if bins < 2 or not 1 <= subints <= count:
            raise ValueError("Nombre de phases ou de sous-intégrations invalide")
        self.phase_delay_s = model.delay_s(series)
        self.model, self.freq, self.bins = model, series.frequency_mhz, bins
        self.start, self.dt, self.length = series.start_s, series.dt_s, count
        self.mjd, self.site = series.mjd, series.meta.get("site")
        self.subints = subints
        self.by_freq = np.zeros((2,bins,len(self.freq)))
        self.by_time = np.zeros((2,subints,bins))
        self.by_half = np.zeros((2,2,bins))
        self.valid_points = 0
        self.good_turns = set()

    def add(self, series, first):
        samples = np.arange(first,first+len(series.power),dtype=np.int64)
        if (first < 0 or samples[-1] >= self.length or not np.array_equal(series.frequency_mhz,self.freq)
                or self.dt != series.dt_s):
            raise ValueError("Incompatibilité des grilles")
        t = samples*self.dt
        if self.model.frame == "relative":
            t += self.start
        else:
            t -= self.phase_delay_s
        turns = self.model.rotations(t,mjd=self.mjd,site=self.site)
        # A tiny tolerance makes exact phase boundaries stable to floating-point ulps.
        b = self.bins
        phase = np.floor(turns*b+1e-9).astype(np.int64) % b
        sub = samples*self.subints//self.length
        half = samples*2//self.length
        h = csr_matrix((np.ones(len(samples),dtype=np.float32),(phase,np.arange(len(samples)))),
                       shape=(b,len(samples)))
        values = series.power*series.weights
        live = np.any(series.weights>0,axis=1)
        self.valid_points += int(live.sum())
        self.good_turns.update(np.unique(np.floor(turns[live]).astype(np.int64)))
        p, w = values.sum(axis=1,dtype=float), series.weights.sum(axis=1,dtype=float)
        for i, (matrix,vector) in enumerate(((values,p),(series.weights,w))):
            self.by_freq[i] += h @ matrix
            self.by_time[i] += _hist(sub*b+phase,vector,self.subints*b).reshape(-1,b)
            self.by_half[i] += _hist(half*b+phase,vector,2*b).reshape(2,b)
        return p,w

    def finish(self):
        time_power,time_weights = self.by_time
        sums, weights = self.by_freq
        coverage = time_weights.sum(axis=0)
        profile = _mean(time_power.sum(axis=0),coverage)
        if not np.isfinite(profile).any():
            raise ValueError("Aucune donnée de poids positif")
        bands = np.array_split(np.argsort(self.freq),2)
        result = dict(phase=(np.arange(self.bins)+.5)/self.bins,profile=profile,
            coverage=coverage,frequency_mhz=self.freq.copy(),two_turns=np.tile(profile,2),
            phase_time=_mean(time_power,time_weights),phase_frequency=_mean(sums,weights).T,
            subbands=np.stack([_mean(sums[:,ix].sum(1),weights[:,ix].sum(1)) for ix in bands]),
            halves=_mean(*self.by_half),time_coverage=time_weights.sum(1),
            channel_mask=weights.sum(0)==0,frequency_weights=weights.T,time_weights=time_weights,
            time_s=self.start+(np.arange(self.subints)+.5)*self.dt*self.length/self.subints,
            delay_ms=1000*delays(self.freq,self.model.dm),smear_ms=smear_ms(self.freq,self.model.dm),
            usable_s=np.array(self.valid_points*self.dt),turns_observed=np.array(len(self.good_turns)))
        return result


def fold(series: Series, model: Model, bins=256, subints=32, correct=True):
    """Fold a filterbank. Carry look-ahead across all internal read boundaries."""
    acc = _Fold(model,series,len(series.power),bins,subints)
    extra = int(np.ceil(delays(series.frequency_mhz,model.dm).max()/series.dt_s)) if correct else 0
    for start in range(0,len(series.power),16384):
        end = min(start+16384,len(series.power))
        data = series.slice(start,min(end+extra,len(series.power)))
        if correct:
            data = dedisperse(data,model.dm,end-start)
        acc.add(data,start)
    return acc.finish()


def refine_period(series, model, periods, split, bins=256):
    """Select by peak excess in the first interval, then evaluate the fixed choice once."""
    if not 0 < split < len(series.power) or not len(periods):
        raise ValueError("Séparer sélection et confirmation")
    selected = series.slice(0,split)
    scores = []
    for period in periods:
        trial = fold(selected,replace(model,period_s=float(period)),bins,1)
        p = trial["profile"]
        scores.append(float(np.nanmax(p)-np.nanmedian(p)))
    best = replace(model,period_s=float(periods[np.argmax(scores)]))
    confirmation = fold(series.slice(split,len(series.power)),best,bins,1)
    return best,np.asarray(scores),confirmation


def _pulse_template(frequencies):
    # The injected period in milliseconds is exactly 17863/25. Reuse 25 rotations.
    t = np.arange(17863)[:,None]*.001
    lag = 4148.808*26*(1/frequencies**2-1/1500.**2)
    offset = np.remainder(t-lag+.2*.71452,.71452)-.5*.71452
    return (.6*np.exp(-4*math.log(2)*(offset/.006)**2)).astype(np.float32)


def _ideal_alignment(template,frequency):
    # One isolated pulse per channel, no noise and no masking.
    source = Series(template[:650],1.,frequency,.001)
    corrected = dedisperse(source,26)
    t = np.arange(650,dtype=float)
    before = (t@source.power)/source.power.sum(0,dtype=float)
    after = (t@corrected.power)/corrected.power.sum(0,dtype=float)
    return float(np.ptp(before)),float(np.ptp(after))


def run_ac12():
    """Deterministic 4096-turn injection. No full-size filterbank needs to be stored."""
    from hashlib import sha256
    from time import perf_counter
    started = perf_counter()
    model = Model(.71452,26)
    seed, rfi, count, bins, subints = 26122612, 73, math.ceil(.71452*4096*1000), 256, 32
    frequency = np.linspace(1300.,1500.,256)
    template = _pulse_template(frequency)
    before, after = _ideal_alignment(template,frequency)
    rng = np.random.default_rng(seed)
    digest = sha256()
    gap = (1_200_000,1_201_000)
    lookahead = 16
    block = 16384
    # Second implementation, fixed to this experiment. Direct lag sums followed
    # by rational phase bins. It never uses dedisperse(), Model or _Fold.
    lags = np.array([round(4148808*26*(f**-2-1500.**-2)) for f in frequency])
    cuts = np.r_[0,np.flatnonzero(lags[:-1]!=lags[1:])+1]
    reference = np.zeros((2,bins))
    wrong = np.zeros((2,subints,bins))
    raw = corrected = None
    tail = np.empty((0,len(frequency)),np.float32)
    for first in range(0,count,block):
        stop = min(first+block,count)
        n = stop-first
        last = min(stop+lookahead,count)
        new_idx = np.arange(first+len(tail),last)
        noise = rng.integers(0,256,(len(new_idx),len(frequency)),dtype=np.uint8)
        x = noise.astype(np.float32)*(.3/255)+.85
        x += template[new_idx%17863]
        x[:,rfi] += 20
        power = np.concatenate((tail,x))
        tail = power[n:].copy()
        digest.update(power[:n])
        if first == 0:
            bad = detect_channels(power[:4096])
        times = np.arange(first,last)
        valid_time = (times < gap[0]) | (times >= gap[1])
        valid = valid_time[:,None] & (~bad[None,:])
        series = Series(power,valid,frequency,.001,first*.001,source="simulation")
        if first == 0:
            raw = _Fold(model,series,count,bins,subints)
            corrected = _Fold(model,series,count,bins,subints)
        raw.add(series.slice(0,n),first)
        p,w = corrected.add(dedisperse(series,26,n),first)
        idx = times[:n]
        trial_phase = np.floor(idx*.001/(model.period_s+5e-6)*bins+1e-9).astype(np.int64)%bins
        trial_key = bins*(idx*subints//count) + trial_phase
        for order,values in enumerate((p,w)):
            wrong[order] += _hist(trial_key,values,bins*subints).reshape(subints,bins)

        folded_idx = (idx*25*bins//17863)%bins
        reference_power = np.zeros(n)
        reference_weight = np.zeros(n)
        # Compare against a separately indexed sum from the raw powers.
        direct = np.add.reduceat(power*valid,cuts,axis=1,dtype=float)
        widths = np.add.reduceat((~bad).astype(int),cuts)
        for group,shift in enumerate(lags[cuts]):
            used = min(n,len(power)-shift)
            reference_power[:used] += direct[shift:shift+used,group]
            reference_weight[:used] += widths[group]*valid_time[shift:shift+used]
        reference[0] += np.bincount(folded_idx,weights=reference_power,minlength=bins)
        reference[1] += np.bincount(folded_idx,weights=reference_weight,minlength=bins)
    data = corrected.finish()
    original = raw.finish()
    data.update(raw_profile=original["profile"], raw_frequency=original["phase_frequency"],
                reference_profile=_mean(*reference), wrong_profile=_mean(*wrong.sum(axis=1)),
                wrong_time=_mean(*wrong), gap_s=np.array(gap)*.001)
    centers = data["phase"]
    use = (centers>.24)&(centers<.34)
    # Fit the drift to the observed centroids over the injection's predeclared pulse gate.
    def centroids(matrix):
        net = matrix[:,use]-np.mean(matrix[:,~use],axis=1,keepdims=True)
        return (net@centers[use])/net.sum(axis=1)
    shifts = (centroids(data["wrong_time"])-centroids(data["phase_time"]))*model.period_s*1000.
    data["shifts_ms"] = shifts
    drift = np.polyfit(data["time_s"],shifts,1)[0]*4096*model.period_s
    error = np.linalg.norm(data["profile"]-data["reference_profile"])/np.linalg.norm(data["profile"])
    summary = dict(schema="ac12/1.0",provenance="simulation",seed=seed,
                   command="python -m pytest -q tests/astro/test_pulsar.py",
                   input_sha256=digest.hexdigest(),period_s=model.period_s,dm=model.dm,
                   injected_turns=4096,turns_observed=int(data["turns_observed"]),
                   phase="relative",channels=256,bins=bins,subintegrations=subints,
                   cadence_ms=1.,pulse_fwhm_ms=6.,rows=count,frequency_mhz=[1300.,1500.],
                   reference_mhz=1500.,max_delay_ms=float(data["delay_ms"].max()),
                   ideal_lag_before_ms=before,ideal_lag_after_ms=after,
                   max_intrachannel_ms=float(data["smear_ms"].max()),
                   masked_channels=np.flatnonzero(data["channel_mask"]).tolist(),
                   gap_s=data["gap_s"].tolist(),peak_bin=int(data["profile"].argmax()),
                   raw_peak=float(data["raw_profile"].max()),peak=float(data["profile"].max()),
                   halves_peak_bins=data["halves"].argmax(axis=1).tolist(),
                   subband_peak_bins=data["subbands"].argmax(axis=1).tolist(),
                   wrong_period_s=model.period_s+5e-6,expected_shift_ms=-20.48,
                   measured_shift_ms=float(drift),reference_l2=float(error),
                   reference="Somme directe par groupe de retard, phases rationnelles entières",
                   pending="Réduction externe PRESTO ou DSPSR et validation en station",
                   elapsed_s=perf_counter()-started)
    return summary, data
