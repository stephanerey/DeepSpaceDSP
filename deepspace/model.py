"""Contrats IQ. Une position est une paire complexe; bornes semi-ouvertes."""
from dataclasses import dataclass, field, replace
from fractions import Fraction
import math
import numpy as np


def index(value):
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
        raise ValueError("Indice JSON décimal attendu")
    return int(value)


@dataclass(frozen=True)
class Frame:
    iq: np.ndarray
    first: int
    fs: float
    center: float | None = None
    origin: int = 0
    session: str = "demo"
    source: str = "simulation"
    stream: str = "A"
    epoch: int = 1
    segment: str = "S1"
    gain: float | None = None
    meta: dict = field(default_factory=dict)

    def __post_init__(self):
        if any(type(n) is not int or n < 0 for n in (self.first, self.origin, self.epoch)):
            raise ValueError("Indice ou époque invalide")
        if not all((self.session, self.stream, self.source, self.segment)):
            raise ValueError("Identité incomplète")
        if self.fs <= 0 or not math.isfinite(self.fs) or any(
                n is not None and not math.isfinite(n) for n in (self.center, self.gain)):
            raise ValueError("Débit ou configuration RF invalide")
        data = np.asarray(self.iq)
        if data.ndim != 1 or not data.size or data.dtype.kind != 'c':
            raise ValueError("Vecteur IQ complexe non vide requis")
        if data.flags.writeable or not data.flags.c_contiguous:
            data = np.frombuffer(data.tobytes(), dtype=data.dtype)
        object.__setattr__(self, 'iq', data)
        object.__setattr__(self, 'meta', dict(self.meta))

    @property
    def rate(self):
        return Fraction(str(self.fs))

    @property
    def count(self):
        return len(self.iq)

    @property
    def end(self):
        return self.first + self.count

    @property
    def t0(self):
        return (self.first - self.origin) / self.fs

    @property
    def identity(self):
        return (self.session, self.source, self.meta.get('server_run_id'), self.stream,
                self.epoch, self.segment, self.meta.get('channel', 0))

    def slice(self, start, stop):
        if not self.first <= start < stop <= self.end:
            raise ValueError("Sélection hors bloc")
        return replace(self, first=start, iq=self.iq[start-self.first:stop-self.first])

    def describe(self):
        time = dict(sample_anchor=str(self.origin), time_domain="relative",
                    time_anchor_s=0, uncertainty_s=None, clock_revision=None,
                    method="sample_counter", host_rx_monotonic_ns=None, utc=None)
        time.update(self.meta.get("time") or {})
        quality = dict(simulated=self.source == "simulation", clipped=None, dropped=None,
                       continuity=None, pointing=None, calibration=None)
        quality.update(self.meta.get("quality") or {})
        return dict(session_id=self.session, source_id=self.source,
                    stream_id=self.stream, server_run_id=self.meta.get('server_run_id'),
                    segment_id=self.segment, epoch=str(self.epoch), channel=self.meta.get('channel', 0),
                    first_sample=str(self.first), count=self.count, fs_num=self.rate.numerator,
                    fs_den=self.rate.denominator, format=self.meta.get("format","CF32"),
                    order="IQ", byte_order="little", full_scale=1, time=time,
                    center_hz_effective=self.center, gain_db=self.gain,
                    quality=quality, unknown_reason="Non fourni par la source",
                    **{k:self.meta.get(k) for k in ("adapter_version", "rf_revision",
                    "conversion_revision", "center_hz_requested", "bandwidth_hz",
                    "agc", "gains", "polarization", "events")})


@dataclass(frozen=True)
class RF:
    center: float | None
    chain: tuple = ()  # (OL corrigé en Hz, signe) du ciel au SDR
    sigma: int = 1
    upstream: float = 0.

    def __post_init__(self):
        if self.sigma not in (-1, 1) or any(s not in (-1, 1) for _,s in self.chain):
            raise ValueError("Signe de conversion invalide")

    def a(self, sky):
        if self.center is None:
            raise ValueError("Centre inconnu")
        for lo, sign in self.chain:
            sky = sign * (sky - lo)
        return self.sigma * (sky - self.center) - self.upstream

    def sky(self, b, q=0.):
        if self.center is None:
            return None
        f = self.center + self.sigma * (b + q + self.upstream)
        for lo, sign in reversed(self.chain):
            f = lo + sign*f
        return f

    def advice(self, envelope, useful, guard=0., avoid_dc=0.):
        lo, hi = min(envelope), max(envelope)
        margin = useful/2 - max(abs(lo),abs(hi)) - guard
        offset = (hi+lo)/2
        if useful/2 - guard - (hi-lo)/2 >= abs(avoid_dc):
            offset -= avoid_dc
        return margin, None if self.center is None else self.center+self.sigma*offset


@dataclass(frozen=True)
class Law:
    q: float = 0.
    slope: float = 0.
    table: tuple = ()  # (temps relatif à l'origine IQ, Hz dans A)
    valid_until: float | None = None
    source: str = 'manual'
    target: str | None = None
    phase0: float = 0.
    bias: float = 0.  # correction numérique constante, indépendante de la trajectoire

    def __post_init__(self):
        if not all(map(math.isfinite, (self.q,self.slope,self.phase0,self.bias))):
            raise ValueError("Loi non finie")
        if self.table:
            t, f = np.asarray(self.table, float).T
            if len(t)<2 or np.any(np.diff(t)<=0) or not np.isfinite(t+f).all():
                raise ValueError("Table invalide, temps croissants requis")

    @classmethod
    def utc(cls, pairs, anchor_s, *, rf=None, nominal=None, **kw):
        if anchor_s is None:
            raise ValueError("Époque UTC non qualifiée")
        return cls(table=tuple((t-anchor_s, f if rf is None else rf.a(nominal*f))
                               for t,f in pairs),source='UTC' if rf is None else 'Antrack',**kw)

    def valid(self, t):
        return ((self.valid_until is None or t<=self.valid_until) and
                (not self.table or self.table[0][0]<=t<=self.table[-1][0]))

    def evaluate(self, t):
        """Fréquence et primitive continue en tours, sans extrapolation."""
        t = np.asarray(t, dtype=float)
        if not (self.valid(t.min()) and self.valid(t.max())):
            raise ValueError("Hors validité de la loi")
        if not self.table:
            return self.q+self.bias + self.slope*t, t*(self.q+self.bias + .5*self.slope*t)
        times, freq = np.asarray(self.table).T
        if self.bias:
            freq = freq + self.bias
        dt = np.diff(times)
        area = np.r_[0, np.cumsum(dt*(freq[1:]+freq[:-1])/2)]
        i = np.clip(np.searchsorted(times,t)-1,0,len(dt)-1)
        u = t-times[i]
        offset = u*(np.diff(freq)/dt)[i]
        return freq[i]+offset, area[i]+u*(freq[i]+.5*offset)

    def mix(self, iq, t):
        cycles = self.evaluate(t)[1]
        return iq * np.exp(-1j*(self.phase0 + 2*np.pi*np.remainder(cycles,1.)))
