"""Extraction FIR polyphasée et analyse bilatérale. Les IQ A restent intacts."""
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
from scipy import signal
from .model import Law, Frame
from .axes import AxisContext
from .aim import in_band


@dataclass(frozen=True)
class Spectrum:
    hz: np.ndarray
    psd: np.ndarray
    start: int
    stop: int
    t0: float
    t1: float
    enbw: float
    q: float = 0.
    gap: bool = False
    radius: int = 0  # support FIR de chaque côté, en échantillons source
    segment: str = "S1"
    context: AxisContext | None = None
    acquisition: object = None


@dataclass(frozen=True)
class FFT:
    n: int = 1000
    window: str = "hann"
    pad: int = 1
    overlap: int = 0

    def __post_init__(self):
        if not (2 <= self.n <= 2_000_000 and 0 <= self.overlap < self.n
                and 1 <= self.pad <= 8 and self.window in ('boxcar','hann','blackman')):
            raise ValueError("FFT, recouvrement ou fenêtre incorrects")

    @lru_cache(maxsize=12)
    def grid(self, fs):
        w = signal.get_window(self.window,self.n,fftbins=True)
        if not np.isfinite(fs) or fs<=0 or not np.isfinite(w).all() or abs(w.sum())<1.e-12:
            raise ValueError("Grille ou normalisation de la fenêtre invalide")
        hz = np.fft.fftshift(np.fft.fftfreq(self.n*self.pad,1/fs))
        return hz, w, fs*np.sum(w*w), fs*np.sum(w*w)/w.sum()**2

    def power(self, x, fs):
        hz,w,den,enbw = self.grid(fs)
        z = np.fft.fft(x*w,n=len(hz),axis=-1)
        return np.fft.fftshift(abs(z)**2/den, axes=-1)


def diagnose(x, dc=False, balance=False):
    """Corrections facultatives appliquées à A seulement, avant mélange."""
    z = x.astype(np.complex128)
    mean = z.mean()
    i, q = z.real-mean.real, z.imag-mean.imag
    vi, vq = np.mean(i*i), np.mean(q*q)
    cross = np.mean(i*q)
    quality = dict(dc_abs=float(abs(mean)), clipped=int(np.count_nonzero(
        (abs(z.real)>=1)|(abs(z.imag)>=1))), ratio_iq=float(np.sqrt(vi/vq)) if vq else None)
    if balance and vi and vq and vi*vq > cross**2:
        z = i + 1j*(q-i*cross/vi)*np.sqrt(vi/(vq-cross**2/vi)) + mean
    return (z-mean if dc else z), quality


def prepare(frame, cfg):
    """Protéger la cible dans A avant tout retrait de moyenne, y compris au passage à zéro."""
    t0, t1 = frame.t0, (frame.end-1-frame.origin)/frame.fs
    law = cfg.law
    protect = True
    if law.valid(t0) and law.valid(t1):
        times = [t0,t1]+[t for t,_ in law.table if t0<t<t1]
        q = law.evaluate(times)[0]
        guard = frame.fs/frame.count
        protect = bool(q.min() <= guard and q.max() >= -guard)
    x, quality = diagnose(frame.iq, cfg.dc and not protect, cfg.balance and not protect)
    quality.update(dc_protected=protect and (cfg.dc or cfg.balance),
                   iq_alert=quality["ratio_iq"] is None or not .9<=quality["ratio_iq"]<=1.1)
    return x, quality


class Stage:
    """L'historique commence toujours sur la grille de décimation.

    Le premier résultat conservé est le premier dont le support est complet.
    Le recouvrement est recalculé seulement sur les derniers taps.
    """
    def __init__(self, m, final):
        self.m = m
        # Coupures normalisées par Nyquist amont. Marge de 24 dB sur le rejet visé.
        edge = .8 if final else .19
        n,beta = signal.kaiserord(104,(1-edge)/m)
        self.delay = ((n+2*m-2)//(2*m))*m
        self.h = signal.firwin(2*self.delay+1,(1+edge)/(2*m),window=('kaiser',beta))
        self.tail = np.empty(0,complex)

    def push(self, x):
        buf = np.concatenate((self.tail,x))
        span = 2*self.delay
        count = max(0,(len(buf)-span+self.m-1)//self.m)
        self.tail = buf[count*self.m:].copy()
        if not count:
            return np.empty(0,complex)
        start = span//self.m
        return signal.upfirdn(self.h,buf,down=self.m)[start:start+count]


class Channel:
    def __init__(self, factor=10, law=Law()):
        if not isinstance(factor,int) or not 1<=factor<=10000:
            raise ValueError("Décimation entière requise")
        self.factor, self.law = factor, law
        self.stages = []
        self.radius = 0
        m = 1
        while factor>1:
            d = next((p for p in (10,8,7,6,5,4,3,2) if factor%p==0),factor)
            factor //= d
            stage = Stage(d, factor==1)
            self.radius += stage.delay*m
            self.stages.append(stage)
            m *= d
        self.next = None

    def push(self, frame):
        if self.next is None:
            self.next = frame.first+self.radius
        t = ((frame.first-frame.origin)+np.arange(frame.count))/frame.fs
        data = self.law.mix(frame.iq,t)
        for stage in self.stages:
            data = stage.push(data)
        if not len(data):
            return None
        first = self.next
        self.next += len(data)*self.factor
        # first est exprimé sur A. La fréquence variable de B reste décrite par sa loi.
        return replace(frame, iq=data, first=first, fs=frame.fs/self.factor,
                       stream='B',center=None,meta={**frame.meta, "stride":self.factor,
                       "radius":self.radius, "input_center_hz":frame.center,
                       "format":"CF32","law":vars(self.law)})


class Windows:
    def __init__(self, cfg, stride=1, radius=0, law=Law(), gap=False):
        self.cfg, self.stride, self.radius, self.law = cfg,stride,radius,law
        self.tail, self.gap = np.empty(0,complex),gap

    def feed(self, frame):
        if frame is None:
            return []
        s = self.stride
        first = frame.first-len(self.tail)*s
        buf = np.concatenate((self.tail,frame.iq))
        n = self.cfg.n
        hop = n-self.cfg.overlap
        count = max(0,(len(buf)-n)//hop+1)
        self.tail = buf[count*hop:].copy()
        if not count:
            return []
        data = np.lib.stride_tricks.sliding_window_view(buf,n)[::hop]
        hz,_,_,enbw = self.cfg.grid(frame.fs)
        powers = self.cfg.power(data, frame.fs)
        context = AxisContext.from_frame(frame, stride=s, law=self.law)
        rows = []
        for j,p in enumerate(powers):
            a = first+j*hop*s
            t0 = (a-frame.origin)/(s*frame.fs)
            t1 = t0+n/frame.fs
            q = float(self.law.evaluate((t0+t1)/2)[0])
            rows.append(Spectrum(hz,p,a,a+n*s,t0,t1,enbw,q,self.gap,self.radius,frame.segment,context))
            self.gap = False
        return rows


@dataclass(frozen=True)
class Config:
    law: Law = Law(3120.,2.)
    factor: int = 10
    a: FFT = FFT(2000)
    b: FFT = FFT(1000)
    dc: bool = False
    balance: bool = False

    @classmethod
    def load(cls, d):
        return cls(Law(**d['law']),d['factor'],FFT(**d['a']),FFT(**d['b']),
                   d.get('dc',False),d.get('balance',False))


class Engine:
    """Une seule chaîne pour direct, fichier et simulation."""
    def __init__(self, cfg=Config()):
        self.cfg, self.last, self.revision = cfg,None,0
        self.reset(False)

    def reset(self, gap=True):
        self.wide = Windows(self.cfg.a,gap=gap)
        self.reset_b(gap)

    def reset_b(self,gap=True):
        c = self.cfg
        self.channel = Channel(c.factor,c.law)
        self.narrow = Windows(c.b,c.factor,self.channel.radius,c.law,gap)
        self.total, self.count, self.reason = None,0,None
        self.revision += 1

    def process(self, frame):
        old = self.last
        if old is not None and (frame.first!=old.end or frame.identity!=old.identity
                or (frame.fs,frame.center,frame.gain)!=(old.fs,old.center,old.gain)
                or frame.meta.get("discontinuity")):
            self.reset()
        self.last = frame
        a = self.wide.feed(frame)
        law = self.cfg.law
        x,self.quality = prepare(frame,self.cfg)
        ta,tb = frame.t0, (frame.end-1-frame.origin)/frame.fs
        if not law.valid(ta) or not law.valid(tb):
            self.reason = "Loi périmée ou hors validité"
        elif not in_band(frame,self.cfg,law):
            self.reason = "Hors bande"
        elif self.reason:
            self.reset_b()
        if self.reason:
            return a,[],None
        b = self.channel.push(replace(frame,iq=x))
        rows = self.narrow.feed(b)
        for row in rows:
            if self.total is None:
                self.total = np.zeros_like(row.psd)
            self.total += row.psd
            self.count += 1
        return a,rows,b
