"""Explorer une hypothèse sans confondre maximum descriptif et confirmation."""
from dataclasses import asdict,dataclass,replace
import hashlib
import numpy as np
from .dsp import Channel,Config,Law,Windows,prepare
from .controls import acquisition, add_coordinates, compare_levels, iq_hash, off_selection
from .model import RF,Frame


@dataclass(frozen=True)
class Hypothesis:
    session: str
    segment: str
    used: tuple[int,int]
    origin: int
    fs: float
    law: Law
    residual: float
    drift: float
    reference_s: float
    n: int
    window: str
    factor: int
    dc: bool=False
    balance: bool=False
    selection_sha256: str | None=None
    configuration: tuple | None=None

    def check(self, f):
        if (self.session,self.segment,self.fs,self.origin)!=(f.session,f.segment,f.fs,f.origin):
            raise ValueError("Époque ou segment incompatible")
        a,b=self.used
        if f.first<b and f.end>a:
            raise ValueError("Confirmation refusée sur les données de sélection")
        if self.configuration is not None and self.configuration != acquisition(f):
            raise ValueError("Configuration ou identité de confirmation incompatible")
        if self.selection_sha256 is not None and self.selection_sha256 == iq_hash(f):
            raise ValueError("Confirmation refusée sur une copie de la sélection")
        if f.meta.get("stride", 1)!=1 or not np.isfinite(f.iq).all():
            raise ValueError("Confirmation invalide, IQ A contigus requis")


def ranges(frame):
    return dict(source_start=str(frame.first),source_end_exclusive=str(frame.end))


def _branch(f, law, cfg):
    channel=Channel(cfg.factor,law)
    b=channel.push(f)
    if b is None or b.count<cfg.b.n:
        raise ValueError("Sélection trop courte pour la FFT et la durée du filtre")
    rows=Windows(cfg.b,cfg.factor,channel.radius,law).feed(b)
    return b,rows


def _locked(b,hyp,cfg,weights=None):
    """Spectre après mélange au seul couple déjà sélectionné, sans optimiser le témoin."""
    n=hyp.n
    t=(b.first-hyp.origin)/hyp.fs+np.arange(b.count)/b.fs-hyp.reference_s
    edge=hyp.residual+hyp.drift*t[[0,-1]]
    if edge.min() < -b.fs/2 or edge.max() >= b.fs/2:
        raise ValueError("Hypothèse figée hors bande du témoin")
    y=Law(hyp.residual,hyp.drift).mix(b.iq,t)
    rows=cfg.b.power(y[:len(y)//n*n].reshape(-1,n),b.fs)
    return np.average(rows,axis=0,weights=weights)


def verify(hyp,f):
    """Le couple testé est imposé avant de présenter la portion réservée."""
    hyp.check(f)
    from .dsp import FFT
    cfg=Config(hyp.law,hyp.factor,b=FFT(hyp.n,hyp.window),dc=hyp.dc,balance=hyp.balance)
    x,quality=prepare(f,cfg)
    b,_=_branch(replace(f,iq=x),hyp.law,cfg)
    p=_locked(b,hyp,cfg)
    return dict(used=ranges(f),psd_at_fixed_hz=float(p[hyp.n//2]),windows=b.count//hyp.n,
                local_peak_hz=float(cfg.b.grid(b.fs)[0][p.argmax()]),iq_sha256=iq_hash(f),
                fixed_residual_hz=hyp.residual,fixed_drift_hz_s=hyp.drift,
                reference_s=hyp.reference_s,quality=quality,global_p=None,
                classification="Contrôle disjoint, seuil non qualifié")


def examine(f, cfg, rf, slopes, span_hz, *, weights=None, chunk_s=60., excluded=(), holdout=True,
            off: Frame | None=None, off_rf: RF | None=None):
    """Grille sur la portion de sélection. Les poids ne modifient que le diagnostic comparatif."""
    from .search import search,Tracker,interference,replica
    from .integration import integrate
    if cfg.b.n%2 or cfg.b.pad!=1 or cfg.b.overlap!=0:
        raise ValueError("Recherche sur N pair, K=N, sans recouvrement")
    if f.center != rf.center or f.meta.get("stride",1)!=1 or f.stream=="B":
        raise ValueError("Référence RF incohérente ou voie A indisponible")
    if off is None and off_rf is not None:
        raise ValueError("Configuration OFF sans témoin")
    part=f
    if holdout:
        split=f.first+f.count//2
        part=f.slice(f.first,split)
    law=cfg.law
    if not law.valid(part.t0) or not law.valid((f.end-1-f.origin)/f.fs):
        raise ValueError("La loi ne couvre pas toute la sélection")
    corrected,quality=prepare(part,cfg)
    work=replace(part,iq=corrected)
    b,rows=_branch(work,law,cfg)
    baseline=float(law.evaluate(part.t0)[0])
    fixed=Law(baseline)
    if law.table:
        wrong=Law(table=tuple((t,2*baseline-q-law.bias) for t,q in law.table))
    elif law.slope:
        wrong=Law(2*baseline-law.q-law.bias,-law.slope)
    else:
        # Distinguish a flat prediction from its null control by a two-bin sweep.
        drift=np.copysign(2*b.fs/cfg.b.n/(part.count/part.fs),-baseline)
        wrong=Law(baseline-drift*part.t0,float(drift))
    _,control=_branch(work,fixed,cfg)
    _,negative=_branch(work,wrong,cfg)
    # Le temps de grille résiduel commence au premier centre DDC de cette sélection.
    r=search(b.iq,b.fs,cfg.b.n,np.asarray(slopes,float),span_hz=span_hz,window=cfg.b.window)
    hyp=Hypothesis(f.session,f.segment,(part.first,part.end),f.origin,f.fs,law,
                   float(r.best_hz),float(r.best_slope),rows[0].t0,cfg.b.n,cfg.b.window,cfg.factor,
                   cfg.dc,cfg.balance,iq_hash(part),acquisition(part))
    # Poursuite visible strictement en aval de la sélection, jamais un préfiltre de recherche.
    tracker=Tracker(2*b.fs/cfg.b.n)
    tracks=[]
    for row in rows:
        detections=tracker.step(row.t0,row.hz,row.psd,20*np.median(row.psd))
        tracks.extend((row.t0,track.identifier,track.hz,track.drift,track.width,
                       ["acquisition","suivi","ambiguïté","recherche","perte"].index(track.status))
                      for track in detections)
    flags=interference(b.iq,b.fs,cfg.b.n)
    projection=replica(b.iq[:cfg.b.n],b.fs,hyp.residual,hyp.drift,window=cfg.b.window)
    result_check=None
    if holdout:
        result_check=verify(hyp,f.slice(split,f.end))
    def avg(seq):
        return integrate(seq,weights=weights,excluded=excluded,chunk_s=chunk_s,fft=cfg.b)
    total=avg(rows)
    if not total.useful_s:
        raise ValueError("Aucune fenêtre de poids positif")
    before=avg(control).psd
    witness=avg(negative).psd
    hz=rows[0].hz
    times=np.array([(row.t0+row.t1)/2 for row in rows])
    peak=np.array([np.argmax(row.psd) for row in rows])
    predictions=np.array([row.q for row in rows])
    raw=hz[peak]+predictions
    levels=np.array([row.psd[p] for row,p in zip(rows,peak)])
    noise=np.array([np.median(row.psd)/np.log(2) for row in rows])
    # Fréquence et dérive au milieu de l'intervalle de sélection.
    mid=(times[0]+times[-1])/2
    fine=hyp.residual+hyp.drift*(mid-hyp.reference_s)
    a=float(law.evaluate(mid)[0])+fine
    data=dict(tracks=np.asarray(tracks,float).reshape(-1,6),occupancy=flags.occupancy,
              suggested_mask=flags.mask,hz=hz,corrected=total.psd,fixed=before,wrong=witness,
              difference=total.psd-before,grid_hz=r.hz,slopes=r.slopes,score=r.score,power=r.power,
              time_s=times,raw_hz=raw,residual_hz=hz[peak],prediction_hz=predictions,
              peak_psd=levels,noise_psd=noise,weights=total.weights,
              zero_psd=np.array([row.psd[len(row.psd)//2] for row in rows]),
              convergence=total.convergence,convergence_s=total.times,
              peak_noise_ratio=np.divide(levels,noise,out=np.zeros_like(levels),where=noise>0))
    report=dict(qualification="Candidat exploratoire · seuil global non qualifié",
                visible_states=["acquisition","suivi","ambiguïté","recherche","perte"],
                visible_gate="2 bins, détection à 20 fois la médiane de la PSD instantanée",
                first_replica_power=float(abs(projection)**2),interference_policy="Masque proposé, non appliqué",
                anchor=str(f.origin),source_rate=f.fs,selection=ranges(part),confirmation=result_check,segment_id=f.segment,
                uncertainty="Résolution de grille, aucune incertitude instrumentale connue",
                start_s=rows[0].t0,end_s=rows[-1].t1,used_s=float(total.useful_s),
                rejected_s=float(total.rejected_s),residual_hz=hyp.residual,
                drift_hz_s=hyp.drift,reference_s=hyp.reference_s,f_A_hz=a,f_B_hz=fine,
                epoch_s=mid,sky_hz=rf.sky(a),center_hz_effective=f.center,
                enbw_hz=float(r.enbw),grid_trials=int(r.score.size),peak=r.measurement,
                quality=quality,pointing=(f.meta.get("quality") or {}).get("pointing"),
                controls=["fixed","wrong"],off=None,iq_sha256=hashlib.sha256(f.iq).hexdigest(),
                peak_score=float(np.nanmax(r.score)))
    settings=dict(used=[ranges(f)],processing=asdict(cfg),rf=asdict(rf),mask=[],
                  weights=total.weights.tolist(),chunk_s=chunk_s,excluded=[[str(a),str(b)] for a,b in excluded],
                  controls=[asdict(fixed),asdict(wrong)],slopes=list(map(float,slopes)),span_hz=span_hz,
                  selection_policy="Grille non pondérée sur la sélection. Poids sur les trois spectres comparés uniquement.")
    settings.update(holdout=holdout,selection_sha256=hyp.selection_sha256,
                    frozen_hypothesis=dict(residual_hz=hyp.residual,drift_hz_s=hyp.drift,
                                           reference_s=hyp.reference_s))
    report.update(control_status="Témoin OFF absent",global_p=None,
                  classification="Candidat",compatible=None,identified_interference=None)
    fixed_hz=baseline+hz[[np.argmax(row.psd) for row in control]]
    add_coordinates(data,report,rf,fixed_hz)
    if off is not None:
        sample,info=off_selection(f,part,off,rf,off_rf)
        # Compare at equal elapsed time. Preserve original OFF coordinates in info.
        aligned=replace(sample,first=part.first,origin=part.origin)
        off_iq,off_quality=prepare(aligned,cfg)
        off_b,off_rows=_branch(replace(aligned,iq=off_iq),law,cfg)
        off_total=avg(off_rows)
        if not np.array_equal(total.weights,off_total.weights):
            raise ValueError("Les poids des témoins doivent rester identiques")
        on_locked=_locked(b,hyp,cfg,total.weights)
        off_locked=_locked(off_b,hyp,cfg,total.weights)
        levels=compare_levels(on_locked,off_locked,hz)
        data.update(off=off_total.psd,on_minus_off=total.psd-off_total.psd,
                    on_locked=on_locked,off_locked=off_locked)
        settings.update(off=info)
        report["controls"].append("off")
        report["off"]=dict(**info,**levels,quality=off_quality,used_s=float(off_total.useful_s),
                           windows=int(off_total.count))
        report["control_status"]={
            None:"Témoin OFF · fond non mesurable",
            False:"Témoin OFF · critère descriptif non atteint",
            True:"Présence possible en OFF · ambiguïté à examiner"
        }[levels["counterpart"]]
        if levels["counterpart"]:
            report["classification"]="Candidat ambigu"
            if report["if_span_hz"] is not None and report["if_span_hz"]<=b.fs/cfg.b.n:
                report["control_status"]+=" · raie stable en FI, origine à vérifier"
        settings["selection_policy"]="Grille ON non pondérée. Poids communs aux spectres ON et OFF."
    return settings,report,data
