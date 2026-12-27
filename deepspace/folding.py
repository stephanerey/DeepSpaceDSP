"""Parcours opérateur pour un pulsar connu. Toutes les mesures partent des puissances."""
from dataclasses import asdict,replace
from hashlib import sha256
import numpy as np
from .pulsar import fold, Model, refine_period


def _fingerprint(series):
    digest=sha256()
    for array in (series.frequency_mhz,series.power,series.weights):
        digest.update(str((array.shape,array.dtype)).encode())
        for i in range(0,len(array),8192):
            digest.update(np.ascontiguousarray(array[i:i+8192]))
    return digest.hexdigest()


def _peak(values):
    return int(np.nanargmax(values)) if np.isfinite(values).any() else None


def _offsets(before, after, period):
    """Écart signé, enroulé sur un tour. Maximum par sous-intégration."""
    out=np.full(len(before),np.nan)
    for i,(ref,tst) in enumerate(zip(before,after)):
        a,b=_peak(ref),_peak(tst)
        if a is not None and b is not None:
            out[i]=((b-a)/len(ref)+.5)%1*period*1000-period*500
    return out


def _holes(series):
    """Plages de poids nul sur tous les canaux, sans copier le banc en mémoire."""
    invalid=np.empty(len(series.power),bool)
    for i in range(0,len(invalid),8192):
        invalid[i:i+8192]=~np.any(series.weights[i:i+8192]>0,axis=1)
    cuts=np.flatnonzero(np.diff(np.r_[False,invalid,False])).reshape(-1,2)
    return series.start_s+(cuts-.5)*series.dt_s


def analyse(series, model, *, bins=256, subints=32, step_us=0., witness_us=5., info=None):
    if (not isinstance(model,Model) or not np.isfinite([step_us,witness_us]).all()
            or step_us<0 or witness_us==0 or model.period_s+witness_us*1e-6<=0):
        raise ValueError("Période ou témoins de repliement incompatibles")
    if len(series.power)<subints or series.dt_s>=model.period_s:
        raise ValueError("Pas de temps ou durée de sélection incompatible avec le repliement")
    report=dict(info or {})
    report.update(input_sha256=_fingerprint(series),phase=model.frame,model=asdict(model),
                  source=series.source,metadata=series.meta,mjd=series.mjd,dt_s=series.dt_s,
                  bins=bins,subints=subints,reference_mhz=float(max(series.frequency_mhz)),
                  nearest_sample="au plus proche, demi-pas arrondi vers le haut",
                  resolution_ms=model.period_s*1000/bins)
    if step_us:
        if model.frame!="relative":
            raise ValueError("L’affinage local modifie le modèle. Sélectionnez une période relative.")
        grid=model.period_s+np.arange(-2,3)*step_us*1e-6
        split=len(series.power)//2
        model, scores, confirm=refine_period(series,model,grid,split,bins=bins)
        report["local_search"]=dict(selection_rows=[0,split],confirmation_rows=[split,len(series.power)],
            periods_s=grid.tolist(),scores=scores.tolist(),selected_period_s=model.period_s,
            confirmation_peak_bin=_peak(confirm["profile"]),global_probability=None)
    out=fold(series,model,bins=bins,subints=subints,correct=True)
    raw=fold(series,model,bins=bins,subints=subints,correct=False)
    witness=replace(model,period_s=model.period_s+witness_us*1.e-6)
    wrong=fold(series,witness,bins=bins,subints=subints,correct=True)
    out.update(raw_profile=raw["profile"],raw_frequency=raw["phase_frequency"],
               wrong_profile=wrong["profile"],wrong_time=wrong["phase_time"],
               shifts_ms=_offsets(out["phase_time"],wrong["phase_time"],model.period_s),
               gaps_s=_holes(series))
    report.update(period_s=model.period_s,dm=model.dm,wrong_period_s=witness.period_s,
                  resolution_ms=model.period_s*1000/bins,usable_s=float(out["usable_s"]),
                  turns_observed=int(out["turns_observed"]),peak_bin=_peak(out["profile"]),
                  masked_channels=np.flatnonzero(out["channel_mask"]).tolist(),
                  lost_intervals=len(out["gaps_s"]),max_delay_ms=float(out["delay_ms"].max()),
                  worst_smear_ms=float(out["smear_ms"].max()),
                  halves_peak_bins=[_peak(part) for part in out["halves"]],
                  subband_peak_bins=[_peak(part) for part in out["subbands"]],
                  offsets="Écart circulaire des maxima par intervalle, en ms",
                  qualification=report.get("qualification","Période apparente déclarée, phase relative"))
    return out,report
