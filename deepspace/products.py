"""Produits d'une même extraction. Les IQ A ne sont jamais modifiés."""
from dataclasses import asdict, replace
from hashlib import sha256
import math
from pathlib import Path
import numpy as np
from .dsp import Channel, Law
from .storage import estimate


def plan(cfg, fs, products, free, seconds=7200, cs16=False):
    if not products or set(products)-set("AFBS") or not set(products)&set("AFB"):
        raise ValueError("Sélectionnez la voie A, filtrée ou corrigée")
    rates = {k: (fs if k=="A" else fs/cfg.factor, 4 if k=="A" and cs16 else 8)
             for k in products if k!="S"}
    if "S" in products:
        for name, fft, rate in [("A", cfg.a, fs), ("B", cfg.b, fs/cfg.factor)]:
            rates["PSD "+name] = (rate/(fft.n-fft.overlap), fft.n*fft.pad*8)
    return estimate(seconds, rates, free)


class Sidecar:
    """F reste calé sur la fréquence de départ tandis que B suit la loi variable."""
    def __init__(self, pipe):
        self.pipe, self.rec = pipe, None
        self.last = self.channel = None
        self.outside = False

    def send(self, rec, cmd, data, frame):
        p = self.pipe
        with p.commands:
            if p.recording is rec and not p._enqueue(p.disk, (cmd, data), "disk"):
                p._loss("F" if cmd=="data" else "S", frame)

    def feed(self, f, cfg, rec, a, b, z):
        if not rec:
            self.rec = self.last = self.channel = None
            return
        if self.rec is not rec:
            self.last = self.channel = None
            self.rec = rec
            self.outside = False
        if "F" in rec[1]:
            self.fixed(f, cfg, rec)
        if "S" in rec[1]:
            for kind, rows in (("A", a), ("B", b)):
                stride = 1 if kind=="A" else cfg.factor
                keep = [r for r in rows if r.start-r.radius>=rec[2]]
                if keep:
                    self.send(rec,"spectra",(kind, stride, keep, cfg), f)

    def fixed(self, f, cfg, rec):
        old = self.last
        if old is None or old.identity != f.identity or old.fs != f.fs or old.center != f.center:
            self.channel = None
            self.q = None
        elif (old.end != f.first or old.gain != f.gain or f.meta.get("discontinuity")
              or self.channel and self.channel.factor!=cfg.factor):
            self.channel = None
        self.last = f
        if self.channel is None:
            if self.q is None:
                if not cfg.law.valid(f.t0):
                    if not self.outside:
                        self.pipe.annotate(f.first,"fixed_waiting",reason="Loi initiale indisponible")
                        self.outside = True
                    return
                self.q = float(cfg.law.evaluate(f.t0)[0])
            if cfg.factor > 1 and abs(self.q)+f.fs/(2*cfg.factor) > f.fs/2:
                self.pipe._loss("F", f)
                return
            self.channel = Channel(cfg.factor, Law(self.q, source="fixed_extraction"))
            self.pipe.annotate(f.first,"fixed_start",q_hz=self.q,fs=f.fs/cfg.factor,
                               segment_id=f.segment, source_center_hz=f.center)
        if cfg.law.valid(f.t0):
            outside = abs(float(cfg.law.evaluate(f.t0)[0])-self.q) > .4*f.fs/cfg.factor
            if outside != self.outside:
                self.pipe.annotate(f.first,"fixed_band",outside_passband=outside)
                if outside:
                    self.pipe.report("Cible hors bande utile de la voie fixe F")
                self.outside = outside
        fixed = self.channel.push(f)
        if fixed is not None:
            self.send(rec,"data",(replace(fixed, stream="F"),"F",cfg.factor), f)


def save_spectra(writer, kind, stride, rows, cfg):
    """Les puissances linéaires sont conservées avant réduction graphique."""
    name = "PSD-"+kind+".f64le"
    with (writer.path/name).open("ab") as file:
        for row in rows:
            data = np.asarray(row.psd, dtype="<f8").tobytes()
            offset = file.tell()
            file.write(data)
            file.flush()
            peak = int(np.argmax(row.psd))
            df = float(row.hz[1]-row.hz[0])
            writer.event(row.start, "spectrum", file=name, product=kind, offset=str(offset),
                         sha256=sha256(data).hexdigest(), bins=len(row.hz), df_hz=df,
                         start_hz=float(row.hz[0]), q_hz=row.q, enbw_hz=float(row.enbw),
                         peak_hz=float(row.hz[peak]), power_fs=float(np.sum(row.psd)*df),
                         first_input=str(row.start-row.radius), segment_id=row.segment,
                         stop_input=str(row.stop+row.radius-stride+1), gap=row.gap,
                         t0=row.t0,t1=row.t1,processing=asdict(cfg))


def spectrum(path, event):
    """Lecture bornée et vérifiée d'une FFT exportée, sans relire les IQ."""
    name = event["file"]
    n, offset = int(event["bins"]), int(event["offset"])
    if (name not in {"PSD-A.f64le","PSD-B.f64le"} or not 1<=n<=16_000_000 or
        offset<0 or not math.isfinite(event["df_hz"]) or event["df_hz"]<=0):
        raise ValueError("Index de spectre invalide")
    with (Path(path)/name).open("rb") as file:
        file.seek(offset)
        data = file.read(n*8)
    if len(data)!=n*8 or sha256(data).hexdigest()!=event["sha256"]:
        raise ValueError("Spectre tronqué ou empreinte incorrecte")
    return event["start_hz"]+np.arange(n)*event["df_hz"], np.frombuffer(data,"<f8")
