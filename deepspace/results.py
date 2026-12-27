"""Instantané de mesure. Le vecteur linéaire et sa provenance sont publiés ensemble."""
from dataclasses import dataclass, asdict, replace
from uuid import uuid4

import numpy as np
from .dsp import Config, Spectrum
from .model import RF
from .storage import Reader, Writer


@dataclass(frozen=True)
class Acquisition:
    cfg: Config
    rf: RF
    fs: float
    revision: int
    session: str
    quality: dict
    station: dict
    origin: int
    source: str
    law: object = None


@dataclass(frozen=True)
class Product:
    row: Spectrum
    power: np.ndarray
    first: int
    count: int
    kind: str = "cumulative"

    @property
    def useful(self):
        a=self.row.acquisition
        fft=a.cfg.b
        return (fft.n+(self.count-1)*(fft.n-fft.overlap))*a.cfg.factor/a.fs

    @property
    def span(self):
        return (self.first-self.row.radius,
                self.row.stop+self.row.radius-self.row.acquisition.cfg.factor+1)

    def info(self,gaps=0):
        return dict(count=self.count,useful_s=self.useful,gaps=gaps,excluded=0,
                    segment=self.row.segment,start=self.span[0],stop=self.span[1],record=self)

    @classmethod
    def last(cls,row):
        if row is None or row.acquisition is None:
            raise ValueError("Aucune FFT B exportable dans cette vue")
        return cls(row,row.psd,row.start,1,"last")

    def parameters(self):
        row=self.row
        acq=row.acquisition
        fft=acq.cfg.b
        start,stop=self.span
        b=float(row.hz[np.argmax(self.power)])
        grid=float(row.hz[1]-row.hz[0])
        t0=(self.first-acq.origin)/acq.fs
        label="Cumul scientifique B" if self.kind=="cumulative" else "Dernière FFT B"
        return dict(product=self.kind,qualification=label+" · maximum descriptif",
                    windows=self.count,weighting="uniforme en puissance linéaire",
                    segment_id=row.segment,revision=acq.revision,quality=acq.quality,
                    uncertainty=row.context.uncertainty if row.context else None,
                    source_start=str(start), source_end_exclusive=str(stop),
                    center_hz_effective=acq.rf.center,sky_hz=acq.rf.sky(b,row.q),
                    sky_epoch_s=(row.t0+row.t1)/2,f_A_hz=b+row.q,f_B_hz=b,
                    enbw_hz=float(row.enbw),rbw_hz=acq.fs/acq.cfg.factor/fft.n,
                    bin_spacing_hz=grid,start_s=t0,end_s=row.t1,used_s=self.useful,
                    power_FS=float(self.power.sum()*grid),density="FS/Hz",
                    time_domain="relative",gaps_included=0,excluded_windows=0)


def save_product(record,reader,pipe,root,context):
    row=record.row
    acq=row.acquisition
    start,stop=record.span
    context={**context,"processing":asdict(acq.cfg),"rf":asdict(acq.rf),
             "station":acq.station,"upstream_session":acq.session,"source_id":acq.source}
    if reader is None and pipe.path and pipe.writer_state=="Clos":
        candidate=Reader(pipe.path)
        if candidate.availability(start,stop,segment=row.segment)[0]:
            reader=candidate
    if reader:
        ok,why=reader.availability(start,stop,segment=row.segment)
        if not ok:
            raise ValueError("IQ A indisponibles · "+why)
    if reader and not reader.incomplete and root.resolve() in reader.path.parents:
        dest=reader
    else:
        if not reader:
            f=pipe.extract_frame(start,stop,row.segment)
        path=root/("mesure-"+uuid4().hex[:12])
        with Writer(path,context) as w:
            if reader:
                for part in reader.frames(start=start,stop=stop,segment=row.segment):
                    w.write(part)
            else:
                w.write(f)
        dest=Reader(path)
    span=dict(source_start=str(start),source_end_exclusive=str(stop))
    settings=dict(context,used=[span],mask=[],weights=[1],excluded=[])
    result=record.parameters()
    result["target"]=context["target"]
    if acq.law:
        settings["law_at_end"]=asdict(acq.law)
    analysis=dest.save_analysis(settings,result,dict(hz=row.hz,psd_FS_Hz=record.power))
    return dest.path,analysis
