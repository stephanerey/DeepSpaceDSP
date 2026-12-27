"""Wideband power series and a one-IF, regular-axis SIGPROC filterbank profile."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
import hashlib
import json
from pathlib import Path
import struct

import numpy as np

from .model import Frame, RF
from .axes import AxisContext


def _valid_values(data, *, weights=False):
    """Bound temporary arrays even when checking memory-mapped observations."""
    step = max(1,2**20//data.shape[1])
    for start in range(0,len(data),step):
        block = data[start:start+step]
        if not np.isfinite(block).all() or weights and np.any(block<0):
            return False
    return True


def _site(frame):
    clock = frame.meta.get("time") or {}
    site = frame.meta.get("site") or clock.get("site") or frame.meta.get("station")
    return (site.get("id") or site.get("name")) if isinstance(site,dict) else site


@dataclass(frozen=True)
class Series:
    power: np.ndarray
    weights: np.ndarray
    frequency_mhz: np.ndarray
    dt_s: float
    start_s: float = 0.
    mjd: float | None = None
    source: str = "unknown"
    meta: dict = field(default_factory=dict)

    def __post_init__(self):
        p = np.asarray(self.power)
        f = np.asarray(self.frequency_mhz, float)
        w = np.broadcast_to(np.asarray(self.weights), p.shape)
        if (p.ndim != 2 or not p.size or f.shape != (p.shape[1],) or len(f) < 2
                or not np.isfinite(f).all() or np.any(f <= 0)
                or not (np.all(np.diff(f)>0) or np.all(np.diff(f)<0))
                or not np.isfinite([self.dt_s, self.start_s]).all() or self.dt_s <= 0
                or self.mjd is not None and not np.isfinite(self.mjd)
                or p.dtype.kind not in "fiu" or not _valid_values(p)
                or w.dtype.kind not in "fiub" or not _valid_values(w,weights=True)):
            raise ValueError("Série de puissances ou axe de fréquences invalide")
        object.__setattr__(self, "power", p)
        object.__setattr__(self, "weights", w)
        object.__setattr__(self, "frequency_mhz", f)

    def slice(self, a, b):
        if not 0 <= a < b <= len(self.power):
            raise ValueError("Tranche hors du filtre")
        meta = dict(self.meta)
        mjd = None if self.mjd is None else self.mjd + a*self.dt_s/86400
        if "sigproc" in meta:
            header = dict(meta["sigproc"])
            if "tstart" in header and mjd is not None:
                header["tstart"] = mjd
            if "nsamples" in header:
                header["nsamples"] = b-a
            meta["sigproc"] = header
        if all(key in meta for key in ("source_start","fft","average")):
            size = meta["fft"]*meta["average"]
            first = int(meta["source_start"])
            meta.update(source_start=str(first+a*size),source_end_exclusive=str(first+b*size))
        return replace(self, power=self.power[a:b], weights=self.weights[a:b],
                       start_s=self.start_s+a*self.dt_s, mjd=mjd, meta=meta)

    def masked(self, *, channels=(), gaps=()):
        """Zero channel indices and half-open row intervals without changing the source."""
        weights = self.weights.copy()
        for k in channels:
            if not isinstance(k,(int,np.integer)) or not 0 <= k < weights.shape[1]:
                raise ValueError("Canal à masquer hors bande")
            weights[:,k] = 0
        for a,b in gaps:
            if (not all(isinstance(v,(int,np.integer)) for v in (a,b))
                    or not 0 <= a < b <= len(weights)):
                raise ValueError("Masque de perte hors des lignes du filtre")
            weights[a:b] = 0
        return replace(self, weights=weights)


def channelize(frame: Frame, channels=256, average=1, rf=None):
    """Rectangular, non-overlapping FFTs before probe decimation. First time at center."""
    if (frame.stream == "B" or frame.meta.get("stride", 1) != 1
            or type(channels) is not int or channels < 2 or type(average) is not int or average < 1):
        raise ValueError("Utiliser la voie large et des dimensions entières positives")
    plan = rf or RF(frame.center)
    if plan.center is None or frame.center is not None and frame.center != plan.center:
        raise ValueError("Fréquence de réception inconnue ou incohérente")
    size = channels*average
    count = frame.count//size
    if not count:
        raise ValueError("Bloc trop court")
    x = frame.iq[:count*size].reshape(count, average, channels)
    p = (np.abs(np.fft.fft(x, axis=2)/channels)**2).mean(axis=1)
    f = plan.sky(np.fft.fftshift(np.fft.fftfreq(channels, 1/frame.fs)))/1e6
    clock = frame.meta.get("time") or {}
    mjd = None
    domain = clock.get("time_domain", "relative")
    if domain in ("utc_qualified","file_utc") and clock.get("utc"):
        anchor = datetime.fromisoformat(clock["utc"])
        if anchor.tzinfo is None:
            raise ValueError("Époque sans fuseau")
        elapsed = (frame.first-int(clock.get("sample_anchor",frame.origin))+(size-1)/2)/frame.fs
        mjd = 40587. + (anchor.timestamp()+elapsed)/86400
    elif domain in ("utc_qualified","file_utc"):
        domain = "relative"
    site = _site(frame)
    return Series(np.fft.fftshift(p,axes=1), 1., f, size/frame.fs, frame.t0+(size-1)/(2*frame.fs),
                  mjd, frame.source, dict(session=frame.session, segment=frame.segment,
                  source_start=str(frame.first), source_end_exclusive=str(frame.first+count*size),
                  time_domain=domain, uncertainty_s=clock.get("uncertainty_s"), site=site,
                  clock_revision=clock.get("clock_revision"),
                  fft=channels, average=average, extra_iq=frame.count-count*size))


class ChannelBank:
    """Preserve FFT residue on continuous input. Never construct a window over a gap."""

    def __init__(self, channels=256, average=1, rf=None):
        if type(channels) is not int or channels < 2 or type(average) is not int or average < 1:
            raise ValueError("Dimensions entières positives requises")
        self.channels, self.average, self.rf = channels, average, rf
        self.pending = None
        self.previous = None
        self.breaks = []

    def push(self, frame):
        old = self.previous
        if old is not None and (frame.identity != old.identity or frame.first != old.end
                or frame.fs != old.fs or frame.gain != old.gain or frame.center != old.center
                or frame.meta.get("discontinuity") or _site(frame) != _site(old)
                or AxisContext.from_frame(frame).clock_changed(AxisContext.from_frame(old))):
            self.breaks.append((old.end,frame.first))
            self.pending = None
        self.previous = frame
        if self.pending is not None:
            frame = replace(self.pending, iq=np.concatenate([self.pending.iq,frame.iq]))
        used = frame.count//(self.channels*self.average)*(self.channels*self.average)
        self.pending = frame.slice(frame.first+used, frame.end) if used < frame.count else None
        return channelize(frame, self.channels, self.average, self.rf) if used else None


def channelize_series(frames, channels=256, average=1, rf=None, *, mask_channels=()):
    """Combine a bounded A excerpt, marking any window crossing a gap as unavailable."""
    bank = ChannelBank(channels,average,rf)
    size = channels*average
    origin = previous = None
    blocks, gaps = [], []
    align = False
    for frame in frames:
        if origin is None:
            origin = frame
        if (frame.identity[:-1] != origin.identity[:-1] or frame.fs != origin.fs
                or frame.origin != origin.origin or frame.gain != origin.gain
                or frame.center != origin.center or frame.stream == "B"
                or frame.meta.get("stride",1) != 1):
            raise ValueError("Voie, époque ou configuration du banc incompatible")
        if previous is not None:
            if previous.end > frame.first:
                raise ValueError("Chevauchement des IQ A")
            if (_site(frame) != _site(origin)
                    or AxisContext.from_frame(frame).clock_changed(AxisContext.from_frame(origin))
                    or (frame.meta.get("time") or {}).get("time_domain") !=
                       (origin.meta.get("time") or {}).get("time_domain")):
                raise ValueError("Rupture d’horloge ou changement de site")
            if (previous.end != frame.first or frame.meta.get("discontinuity")
                    or previous.segment != frame.segment):
                gaps.append([str(previous.end),str(frame.first)])
                bank = ChannelBank(channels,average,rf)
                align = True
        previous = frame
        if align:
            start = frame.first+(origin.first-frame.first)%size
            if start >= frame.end:
                continue
            frame = frame.slice(start,frame.end)
            align = False
        block = bank.push(frame)
        if block is not None:
            blocks.append(block)
    if not blocks:
        raise ValueError("Aucune fenêtre complète de puissances")
    n, residue = divmod(previous.end-origin.first,size)
    ref = blocks[0]
    p = np.zeros((n,channels),dtype=ref.power.dtype)
    w = np.zeros((n,channels),dtype=np.float32)
    start_s = origin.t0+(size-1)/(2*origin.fs)
    mjd = None if ref.mjd is None else ref.mjd-(ref.start_s-start_s)/86400
    for block in blocks:
        row = (int(block.meta["source_start"])-origin.first)//size
        if (any(block.meta[k] != ref.meta[k] for k in ("site","time_domain","clock_revision"))
                or (mjd is None) != (block.mjd is None)
                or mjd is not None and abs((block.mjd-mjd)*86400-row*ref.dt_s)>2e-6):
            raise ValueError("Rupture d’horloge ou changement de site")
        p[row:row+len(block.power)] = block.power
        w[row:row+len(block.power)] = block.weights
    meta = dict(ref.meta, source_start=str(origin.first), source_end_exclusive=str(previous.end-residue),
                extra_iq=residue, gaps_iq=gaps)
    uncertainty = [block.meta["uncertainty_s"] for block in blocks]
    meta["uncertainty_s"] = None if None in uncertainty else max(uncertainty)
    result = Series(p,w,ref.frequency_mhz,ref.dt_s,start_s,mjd,ref.source,meta)
    return result.masked(channels=mask_channels)


# SIGPROC string keys have 32-bit lengths. The numeric value type is determined by the key.
_TYPES = {**dict.fromkeys("telescope_id machine_id data_type nchans nifs nbits barycentric pulsarcentric nsamples nbeams ibeam".split(), "i"),
          **dict.fromkeys("tsamp tstart fch1 foff refdm src_raj src_dej az_start za_start period".split(),"d"),
          "source_name": "s", "rawdatafile": "s", "signed": "b"}


def _string(s):
    data = s.encode("utf-8")
    return struct.pack("<i",len(data))+data


def _read(stream,n):
    data = stream.read(n)
    if len(data) != n:
        raise ValueError("En-tête SIGPROC tronqué")
    return data


def _word(stream):
    n, = struct.unpack("<i", _read(stream,4))
    if not 0 <= n <= 4096:
        raise ValueError("Longueur de champ SIGPROC invalide")
    return _read(stream,n).decode("utf-8")


def _digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_fil(path, series):
    """Write float32 powers, time-major, and a linked weight sidecar without pickle."""
    file = Path(path)
    sidecar = file.with_suffix(file.suffix+".weights.npz")
    if sidecar.exists():
        raise FileExistsError(sidecar)
    f = series.frequency_mhz
    step = (f[-1]-f[0])/(len(f)-1)
    if not np.allclose(f, f[0]+step*np.arange(len(f)),rtol=0,atol=max(1e-12,8*np.spacing(f.max()))):
        raise ValueError("Grille régulière requise pour le profil SIGPROC")
    header = dict(series.meta.get("sigproc", {}))
    header.update(source_name=series.source, data_type=1, nifs=1, nbits=32,
                  nchans=len(f), tsamp=series.dt_s, fch1=f[0], foff=step)
    if (header.get("barycentric",0) or header.get("pulsarcentric",0)
            or header.get("signed",0) or not header.keys() <= _TYPES.keys()):
        raise ValueError("Profil d’export SIGPROC incompatible")
    metadata = json.dumps(series.meta, allow_nan=False)
    if (series.power.dtype.kind == "f" and series.power.dtype.itemsize > 4 and
            max(abs(series.power.min()),abs(series.power.max())) > np.finfo("f4").max):
        raise ValueError("Puissance non représentable en float32")
    header.pop("nsamples",None)
    header.pop("tstart",None)
    if series.mjd is not None:
        header["tstart"] = series.mjd
    with file.open("xb") as stream:
        stream.write(_string("HEADER_START"))
        for key,value in header.items():
            kind = _TYPES[key]
            stream.write(_string(key))
            stream.write(_string(value) if kind=="s" else struct.pack("<"+kind,value))
        stream.write(_string("HEADER_END"))
        for i in range(0,len(series.power),16384):
            stream.write(np.asarray(series.power[i:i+16384],dtype="<f4").tobytes())
    with sidecar.open("xb") as stream:
        np.savez_compressed(stream,weights=series.weights,sha256=_digest(file),
                            start_s=series.start_s, meta=metadata)
    return file


def read_fil(path):
    """Accept uncompressed one-IF SIGPROC files. Keep the sign of foff."""
    file = Path(path)
    header = {}
    with file.open("rb") as stream:
        if _word(stream) != "HEADER_START":
            raise ValueError("En-tête SIGPROC absent")
        while (key := _word(stream)) != "HEADER_END":
            if key not in _TYPES or key in header:
                raise ValueError(f"Champ SIGPROC inconnu ou dupliqué {key}")
            kind = _TYPES[key]
            header[key] = (_word(stream) if kind == "s" else
                           struct.unpack("<"+kind, _read(stream,struct.calcsize("<"+kind)))[0])
        offset = stream.tell()
    required = {"data_type","nchans","nifs","nbits","fch1","foff","tsamp"}
    if (not required.issubset(header) or header["data_type"]!=1 or header["nifs"]!=1
            or header["nchans"]<2 or header["nbits"] not in (8,16,32)
            or header.get("barycentric",0) or header.get("pulsarcentric",0) or header.get("signed",0)):
        raise ValueError("Filtre SIGPROC topocentrique mono-IF 8, 16 ou 32 bits requis")
    n = header["nchans"]
    count, remainder = divmod(file.stat().st_size-offset, n*(header["nbits"]//8))
    if remainder or not count or header.get("nsamples",count) != count:
        raise ValueError("Nombre de spectres SIGPROC incohérent")
    dt = {8:"u1",16:"<u2",32:"<f4"}[header["nbits"]]
    powers = np.memmap(file, dtype=dt, mode="r", offset=offset,shape=(count,n))
    f = header["fch1"]+np.arange(n)*header["foff"]
    sidecar = file.with_suffix(file.suffix+".weights.npz")
    weights, start, meta = 1., 0., {}
    if sidecar.is_file():
        with np.load(sidecar, allow_pickle=False) as data:
            if str(data["sha256"]) != _digest(file):
                raise ValueError("Masque étranger au fichier SIGPROC")
            weights, start, meta = data["weights"], float(data["start_s"]), json.loads(str(data["meta"]))
            if weights.shape != powers.shape or not isinstance(meta,dict):
                raise ValueError("Masque SIGPROC de dimensions incompatibles")
    meta.setdefault("time_domain", "file_utc" if "tstart" in header else "relative_file")
    if "tstart" not in header and meta["time_domain"] in ("file_utc","utc_qualified"):
        raise ValueError("Date absolue SIGPROC absente")
    meta.update(sigproc=header, weights_provided=sidecar.exists())
    return Series(powers,weights,f,header["tsamp"],start,header.get("tstart"),
                  header.get("source_name","unknown"),meta)
