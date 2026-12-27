"""Inputs and numerical work for the guided panel. No access to live Qt widgets."""
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
import hashlib
import json
from pathlib import Path
from uuid import uuid4
from types import SimpleNamespace

import numpy as np

from .aim import in_band
from .dsp import Channel
from .model import Frame
from .spectroscopy import HI_REST
from .storage import Range, Reader, Writer, publish

MODES = ("Exploration libre", "Sonde ou balise", "Continuum et transits", "Raie H I",
         "Écho EME", "Pulsar connu")
EXPLORE, DSN, FLUX, HI, ECHO, PULSAR = MODES
RECENT, PICK, ARCHIVE = "Derniers IQ A", "Sélection A", "Session A"
JOURNAL, ASSOCIATE, FIL, DEMO = "Journal WSJT-X seul", "Cycle + IQ A sélectionnés", "Fichier SIGPROC", "Démonstration séparée"


def signature(f):
    return (f.identity, f.fs, f.center, f.gain, f.origin, f.meta.get("agc"),
            f.meta.get("bandwidth_hz"), f.meta.get("gains"), f.meta.get("rf_revision"),
            f.meta.get("segment_rf", f.meta.get("conversion_revision")), f.meta.get("polarization"))


def retained(pipe):
    """Tail actually retained, not a duration derived from the display."""
    if hasattr(pipe,"contiguous"):
        return pipe.contiguous()
    with pipe.lock:
        history = tuple(pipe.history)
    if not history:
        return None
    end = history[-1].end
    current = history[-1]
    for f in reversed(history[:-1]):
        if current.meta.get("discontinuity") or signature(f)!=signature(current) or f.end!=current.first:
            break
        current = f
    return current.first,end,current.segment


def archive_tail(reader, frame):
    if not reader:
        return None
    a = frame.end
    for part in reversed(reader.parts):
        if part["product"]!="A" or part["segment_id"]!=frame.segment:
            continue
        r = Range.parse(part)
        if r.start>=a:
            continue
        if r.stop<a:
            break
        h = part.get("frame") or {}
        extra = h.get("extra") or {}
        if (str(h.get("epoch",frame.epoch))!=str(frame.epoch)
                or h.get("gain_db",frame.gain)!=frame.gain
                or h.get("center_hz_effective",frame.center)!=frame.center
                or "fs_num" in h and h["fs_num"]/h["fs_den"]!=frame.fs):
            break
        a = r.start
        if extra.get("discontinuity"):
            break
    return (a,frame.end,frame.segment) if a<frame.end else None


@dataclass(frozen=True)
class Frozen:
    start: int
    stop: int
    segment: str
    frame: Frame
    reader: Reader | None = None
    blocks: tuple = ()

    def read(self):
        parts = (self.reader.frames("A",self.start,self.stop,segment=self.segment)
                 if self.reader else self.blocks)
        expected = self.start
        arrays = []
        for f in parts:
            if (f.first!=expected or signature(f)!=signature(self.frame)
                    or arrays and f.meta.get("discontinuity")):
                raise ValueError("Changement de configuration ou lacune dans les IQ A")
            arrays.append(f.iq)
            expected = f.end
        if not arrays or expected!=self.stop:
            raise ValueError("Plage IQ A incomplète")
        return replace(self.frame,first=self.start,iq=np.concatenate(arrays))


def freeze(pipe,reader,span):
    start,stop,segment = span
    if not 0<=start<stop:
        raise ValueError("Plage d’IQ A vide")
    if reader:
        ok,why = reader.availability(start,stop,"A",segment=segment)
        if not ok:
            raise ValueError(why)
        frame = next(reader.frames("A",start,stop,block=1,segment=segment))
        return Frozen(start,stop,segment,frame,reader)
    with pipe.lock:
        history = tuple(pipe.history)
    blocks = []
    pos = start
    for f in history:
        if f.segment!=segment or f.end<=start or f.first>=stop:
            continue
        a,b = max(start,f.first),min(stop,f.end)
        if (a!=pos or blocks and (f.meta.get("discontinuity") or signature(f)!=signature(blocks[0]))):
            raise ValueError("Sélection lacunaire, ambiguë ou de configuration variable")
        blocks.append(f.slice(a,b))
        pos = b
    if not blocks or pos!=stop:
        raise ValueError("IQ A sortis du tampon ou sélection lacunaire. Ouvrir la session A.")
    return Frozen(start,stop,segment,blocks[0],blocks=tuple(blocks))


@lru_cache(maxsize=24)
def radius(factor):
    return Channel(factor).radius


def search_config(cfg):
    """The offline grid is independent from FFT interpolation and display overlap."""
    n = cfg.b.n + cfg.b.n%2
    return replace(cfg,b=replace(cfg.b,n=n,pad=1,overlap=0))


def preflight_search(frame,start,stop,cfg,holdout):
    count = (stop-start)//(2 if holdout else 1)
    needed = 2*radius(cfg.factor)+(cfg.b.n-1)*cfg.factor+1
    if count<needed:
        raise ValueError(f"{needed:,} IQ A nécessaires par portion, filtre compris".replace(","," "))
    a,b = (start-frame.origin)/frame.fs,(stop-1-frame.origin)/frame.fs
    if (cfg.law.source=="Antrack/continuous" and not cfg.law.table
            or not cfg.law.valid(a) or not cfg.law.valid(b)):
        raise ValueError("Loi absente ou périmée sur cette plage. Choisir une plage couverte.")
    # Preserve the input metadata and test all table vertices, clock error, LO and filter margins.
    span = SimpleNamespace(t0=a,fs=frame.fs,end=stop,origin=frame.origin,meta=frame.meta)
    if not in_band(span,cfg,cfg.law):
        raise ValueError("La loi ou le canal B dépasse la bande utile de A")


def validate_off(ref, frame, cfg, rf, start, stop):
    if frame.meta.get("agc"):
        raise ValueError("AGC actif. Utiliser un gain fixe.")
    if frame.center is None or rf.center!=frame.center:
        raise ValueError("Fréquence RF de A inconnue ou incohérente")
    if not ref:
        raise ValueError("Mémoriser une référence OFF de A avant de choisir ON.")
    off,fft,old_rf = ref
    if (off.meta.get("agc") or old_rf!=rf or fft!=cfg.a
            or off.source!=frame.source or off.meta.get("channel",0)!=frame.meta.get("channel",0)
            or (off.fs,off.center,off.gain)!=(frame.fs,frame.center,frame.gain)
            or any(off.meta.get(k)!=frame.meta.get(k) for k in
                   ("bandwidth_hz","polarization","agc","gains","rf_revision","segment_rf"))):
        raise ValueError("Référence OFF incompatible. Mémoriser à nouveau avec les réglages ON.")
    if frame.identity==off.identity and start<off.end and stop>off.first:
        raise ValueError("Séparer les plages ON et OFF.")


def span_info(frame):
    return dict(session_id=frame.session,source_id=frame.source,segment_id=frame.segment,
                epoch=str(frame.epoch),first=str(frame.first),end_exclusive=str(frame.end),
                rate_hz=frame.fs,center_hz=frame.center,gain_db=frame.gain,
                agc=frame.meta.get("agc"),time=frame.meta.get("time"),quality=frame.meta.get("quality"),
                rf=frame.meta.get("segment_rf"),station=frame.meta.get("station_profile"),
                iq_sha256=hashlib.sha256(frame.iq).hexdigest())


@dataclass
class Result:
    mode: str
    origin: str
    settings: dict
    report: dict
    arrays: dict
    continuum: object = None
    frame: Frame | None = None

    def export(self,folder):
        """Save exactly the selected result. Existing sessions are never overwritten."""
        dest = Path(folder)/("mesure-"+uuid4().hex[:12])
        dest.mkdir(parents=True,exist_ok=False)
        if self.mode==DSN and self.frame is not None:
            cfg = self.settings["processing"]
            with Writer(dest,dict(provenance=self.origin,target=self.settings["target"],
                                  rf=self.settings["rf"],processing=cfg)) as writer:
                writer.write(self.frame)
            Reader(dest).save_analysis(self.settings,self.report,self.arrays)
        publication = dict(schema="mode-measurement/1.0",mode=self.mode,origin=self.origin,
                           settings=self.settings,result=self.report,arrays="mesure.npz")
        np.savez_compressed(dest/"mesure.npz",**self.arrays)
        publish(dest/"mesure.json",publication)
        return dest


def _index_list(text):
    indices = sorted(set(int(x) for x in text.replace(";",",").split(",") if x.strip()))
    if indices and indices[0]<0:
        raise ValueError("Indice de canal négatif")
    return indices


def _average(f,cfg):
    from .astro_ui import average_spectrum
    axis,power = average_spectrum(f,cfg)
    n = f.count//cfg.a.n
    return axis,power,dict(windows=n,used_s=n*cfg.a.n/f.fs,discarded=f.count-n*cfg.a.n,
                           overlap=0,enbw_hz=float(cfg.a.grid(f.fs)[3]))


def _plateaux(series,zones):
    from .continuum import on_off_on
    labels = np.full(len(series.time_s),-1)
    previous = -np.inf
    for j,(a,b) in enumerate(zones):
        if not previous<=a<b:
            raise ValueError("Séparer les trois plateaux ON, OFF et ON")
        labels[(series.time_s>=a)&(series.time_s<=b)] = 1-j%2
        previous = b
    return on_off_on(series,labels),labels


def adjust_plateaux(result,zones):
    report,labels = _plateaux(result.continuum,zones)
    return replace(result,settings=dict(result.settings,zones=zones),
                   report=dict(result.report,**report),arrays=dict(result.arrays,labels=labels))


def _demo(mode):
    from .astro_ui import load
    stem = {FLUX:"continuum",HI:"ac11",ECHO:"ac11",PULSAR:"ac12"}[mode]
    a,r = load(stem)
    if mode==HI:
        r = r["hi_noisy"]
        a = dict(hz=a["hi_hz"],velocity=a["hi_velocity_kms"],net=a["hi_noisy"],
                 ideal=a["hi_line"],on=a["hi_noisy_on"],off=a["hi_noisy_off"],mask=a["hi_mask"])
    elif mode==FLUX:
        r = r["on_off"]
        a = dict(time_s=a["time_s"],power=a["power"],labels=a["labels"],valid=a["valid"],
                 tau_s=a["tau_s"],allan=a["allan_stationary"])
    elif mode==ECHO:
        a = {k:v for k,v in a.items() if k.startswith("echo")}
        r = {k:v for k,v in r.items() if k.startswith("echo")}
        r.update(delay_s=None,delay_status="Pas de référence d’émission")
    else:
        r["qualification"]="Phase relative · injection AC12"
    return Result(mode,"Démonstration · simulation "+stem.upper(),
                  dict(reference=stem,simulation=True),r,a)


def calculate(mode,origin,request,cfg,rf,settings,off=None):
    """Run on a worker thread with the immutable source selection made on the GUI thread."""
    if settings["entry"]==DEMO:
        return _demo(mode)
    f = request.read() if request else None
    s = dict(settings)
    if f:
        s.update(input=span_info(f),processing=asdict(cfg),rf=asdict(rf))
        if f.stream in ("B","F") or f.meta.get("stride",1)!=1:
            raise ValueError("Ces mesures exigent les IQ A avant décimation")
    if mode==DSN:
        from .candidate import examine
        from .research_ui import load_off
        plan = search_config(cfg)
        preflight_search(f,f.first,f.end,plan,s["holdout"])
        args = {}
        if s.get("witness"):
            count = f.count//2 if s["holdout"] else f.count
            args["off"],args["off_rf"] = load_off(s["witness"],f,count)
            f=replace(f,meta=dict(f.meta,target=s["target"]))
        params,r,data = examine(f,plan,rf,np.arange(-5,6)*s["step"],s["span"],
                                holdout=s["holdout"],weights=s["weights"],chunk_s=s["chunk"],**args)
        s.update(params)
        r.update(target=s["target"],units="FS/Hz · grille de score local",windows=len(data["weights"]))
        return Result(mode,origin,s,r,data,frame=f)
    if mode==FLUX:
        from .continuum import power_series,stability
        if f.meta.get("agc"):
            raise ValueError("AGC actif. Utiliser un gain stable.")
        band = (-s["band"]/2,s["band"]/2) if s["band"] else None
        dt = s["seconds"] or min(.1,f.count/f.fs/60)
        series = power_series(f,seconds=dt,band_hz=band)
        if len(series.time_s)<9:
            raise ValueError("Il faut au moins neuf fenêtres. Réduire la durée d’intégration.")
        stats = stability(series,2**np.arange(int(np.log2(len(series.time_s)))))
        a = dict(time_s=series.time_s,power=series.power,valid=series.valid,
                 tau_s=stats["tau_s"],allan=stats["allan"],dispersion=stats["dispersion"])
        result = Result(mode,origin,s,dict(qualification="Puissance relative",sample_s=series.seconds),
                        a,continuum=series)
        zones = [np.quantile(series.time_s,[j/3+.025,(j+1)/3-.025]).tolist() for j in range(3)]
        return adjust_plateaux(result,zones)
    if mode==HI:
        from .spectroscopy import hi_line,radio_velocity
        validate_off(off,f,cfg,rf,f.first,f.end)
        hz,on,r = _average(f,cfg)
        ref,_,_ = off
        _,base,ref_stats = _average(ref,cfg)
        hz = rf.sky(hz)
        mask = np.zeros(len(hz),bool)
        mask[_index_list(s["masks"])] = True
        if hz[0]>hz[-1]:
            hz,on,base,mask = (v[::-1] for v in (hz,on,base,mask))
        center = s["rest"]+s["line_offset"]
        band = (center-s["width"],center+s["width"])
        if band[0] <= hz[0] or band[1] >= hz[-1]:
            raise ValueError("Bande H I hors de A. Vérifier la RF et les témoins latéraux.")
        line,net = hi_line(hz,on,base,mask=mask,band=band,rest_hz=s["rest"],
                           rest_source="PRD 1.0 §16" if s["rest"]==HI_REST else "Saisie opérateur")
        r.update(line,reference=span_info(ref),off_stats=ref_stats)
        return Result(mode,origin,s,r,dict(hz=hz,on=on,off=base,mask=mask,net=net,
                                         velocity=radio_velocity(hz,s["rest"])))
    if mode==ECHO:
        from .spectroscopy import import_wsjt,echo
        if s["entry"] in (JOURNAL,ASSOCIATE):
            logs = import_wsjt(s["path"],s["date"])
            if not 1<=s["cycle"]<=len(logs):
                raise ValueError(f"Numéro de cycle entre 1 et {len(logs)}")
            record = logs[s["cycle"]-1]
            if f is None:
                return Result(mode,origin,s,dict(record,rows=len(logs),qualification="Journal seul"),
                              dict(cycle=np.arange(1,len(logs)+1),snr_db=np.array([v["snr_db"] for v in logs]),
                                   offset_hz=np.array([v["offset_hz"] for v in logs])))
            from .echoes import measure_cycle
            r,a = measure_cycle(f,record,fft_samples=cfg.a.n,center_hz=s["center"],
                                half_signal_hz=s["width"],half_total_hz=s["outer"])
            return Result(mode,origin,s,r,dict(hz=a["frequency_a_hz"],net=a["net_fs_hz"],
                                              power=a["psd_fs_hz"]))
        hz,p,r = _average(f,cfg)
        center,width,outer = s["center"],s["width"],s["outer"]
        if not 0<width<outer or abs(center)+outer>f.fs/2:
            raise ValueError("Bandes de signal et de bruit incompatibles avec A")
        keep = abs(hz-center)<=outer
        line,net = echo(hz[keep],p[keep],band=(center-width,center+width),duration_s=r["used_s"])
        r.update(line,delay_status="Retard indisponible · aucune référence d’émission")
        return Result(mode,origin,s,r,dict(hz=hz[keep],power=p[keep],net=net))
    if mode==PULSAR:
        from .filterbank import channelize,read_fil
        from .folding import analyse
        from .ephemeris import prepare
        from .pulsar import Model
        series = read_fil(s["path"]) if f is None else channelize(f,s["channels"],s["average"],rf)
        masks = _index_list(s["masks"])
        if masks:
            series = series.masked(channels=masks)
        model = Model(s["period"],s["dm"])
        series,model,info = prepare(series,model)
        a,r = analyse(series,model,info=info,bins=s["bins"],subints=s["subints"],witness_us=s["trial"])
        return Result(mode,origin,s,r,a)
    hz,p,r = _average(f,cfg)
    center = s["center"]
    width = s["width"]
    if width<=0 or abs(center)+width>f.fs/2:
        raise ValueError("La bande de mesure sort de A")
    inside = abs(hz-center)<=width
    side = abs(hz-center)>width+2*f.fs/cfg.a.n
    if not inside.any() or not side.any():
        raise ValueError("Élargir la bande ou conserver des témoins de bruit")
    peak = int(np.argmax(np.where(inside,p,-np.inf)))
    r.update(peak_a_hz=float(hz[peak]),sky_hz=rf.sky(float(hz[peak])),
             power_fs=float(p[inside].sum()*(hz[1]-hz[0])),background_fs_hz=float(np.median(p[side])),
             units="FS et FS/Hz",qualification="Maximum descriptif de la bande A")
    return Result(mode,origin,s,r,dict(hz=hz,power=p))
