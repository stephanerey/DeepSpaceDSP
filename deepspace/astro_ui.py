"""Mesures sur A et contrôles graphiques des simulations de radioastronomie."""
import json
from pathlib import Path
from uuid import uuid4

import numpy as np
import pyqtgraph as pg
from PyQt5 import QtCore as C, QtWidgets as W
from .research_ui import plot,Task
from .storage import Writer,Reader
from .dialogs import controls
from .folding_ui import fold_input, export_bank

PROOF=Path(__file__).resolve().parents[1]/"proof"
CYAN,GREEN,AMBER,PINK,GRAY="#39d5e4","#74e5b9","#ffcc78","#ff9dad","#849cb4"


def lines(title,xname,yname,x,*series):
    p=plot(title,xname,yname)
    for (name,y),color in zip(series,(CYAN,AMBER,GREEN,PINK,GRAY)):
        p.plot(x,y,pen=pg.mkPen(color,width=1.5),name=name,connect="finite")
    return p


def image_plot(title,xname,yname,x,y,z):
    p=pg.PlotWidget(background="#071522",title=title)
    p.setLabel("bottom",xname)
    p.setLabel("left",yname)
    values=np.asarray(z,float)
    if values.shape!=(len(y),len(x)):
        raise ValueError(f"Axes de carte incohérents pour {title}")
    dx=(x[-1]-x[0])/(len(x)-1) if len(x)>1 else 1
    dy=(y[-1]-y[0])/(len(y)-1) if len(y)>1 else 1
    if dy<0:
        values=values[::-1]
        y=y[::-1]
        dy=-dy
    item=pg.ImageItem(values,axisOrder="row-major")
    item.setLookupTable(pg.colormap.get("viridis").getLookupTable())
    if np.isfinite(values).any():
        lo,hi=np.nanpercentile(values,[1,99.8])
        if hi>lo:
            item.setLevels((lo,hi))
    p.addItem(item)
    item.setRect(C.QRectF(float(x[0]-dx/2),float(y[0]-dy/2),len(x)*dx,len(y)*dy))
    return p


class Report(W.QDialog):
    def __init__(self,parent,name,subtitle):
        super().__init__(parent)
        self.resize(1100,760)
        self.setWindowTitle("DeepSpaceDSP   /   "+name)
        layout=W.QVBoxLayout(self)
        heading=W.QLabel(name,objectName="title")
        layout.addWidget(heading)
        self.caption=W.QLabel(subtitle,objectName="info")
        self.caption.setWordWrap(True)
        layout.addWidget(self.caption)
        self.tabs=W.QTabWidget()
        layout.addWidget(self.tabs)
        self.parent_window=parent
        parent.windows.append(self)

    def page(self,title,*widgets):
        page=W.QWidget()
        page.setObjectName("astroPage")
        page.setStyleSheet("QWidget#astroPage {background:#102236;}")
        grid=W.QGridLayout(page)
        for i,widget in enumerate(widgets):
            columns=2 if len(widgets)>2 else 1
            grid.addWidget(widget,i//columns,i%columns)
        self.tabs.addTab(page,title)

    def summary(self,report):
        content=json.dumps(report,indent=2,ensure_ascii=False,default=lambda v:v.tolist())
        panel=W.QPlainTextEdit(content)
        panel.setReadOnly(True)
        self.tabs.addTab(panel,"Paramètres et résultats")
        self.show()
        return self


def load(stem):
    with np.load(PROOF/(stem+".npz"),allow_pickle=False) as data:
        arrays=dict(data)
    return arrays,json.loads((PROOF/(stem+".json")).read_text(encoding="utf-8"))


def continuum(main):
    a,d=load("continuum")
    w=Report(main,"Continuum et transits", f"Simulation   /   Y = {d['on_off']['y']:.4f}   ·   Tᵣₓ = {d['calibration']['trx_k']:.1f} K   ·   Centre {d['transit']['noisy']['center_deg']:.4f}°   ·   Largeur à mi-hauteur {d['transit']['noisy']['fwhm_deg']:.4f}°")
    x=a["angle_deg"]
    base=lines("Transit moyen et modèle","Écart angulaire (°)","Puissance relative",x,
               ("Cumul",a["combined"]),("Modèle",a["fitted"]),("Fond",a["background"]))
    res=lines("Résidus hors points masqués","Écart angulaire (°)","Écart relatif",x,("Résidus",a["residual"]))
    individual=lines("Passages retenus","Écart angulaire (°)","Puissance relative",x,
                     *((f"Scan {i+1}",np.where(mask,np.nan,y)) for i,(y,mask)
                       in enumerate(zip(a["scans"],a["transit_mask"]))))
    mask=lines("Exclusions des passages","Écart angulaire (°)","Masque",x,("Au moins un rejet",a["transit_mask"].any(0).astype(float)))
    w.page("Transits",base,individual,res,mask)
    t=a["time_s"]
    on=lines("Mesure à gain fixe","Temps (s)","Puissance relative",t,
             ("ON",np.where((a["labels"]==1)&a["valid"],a["power"],np.nan)),
             ("OFF",np.where((a["labels"]==0)&a["valid"],a["power"],np.nan)))
    allan=lines("Variance d’Allan de la puissance relative","Durée (s)","Variance",a["tau_s"],
                ("Stationnaire",a["allan_stationary"]),("Dérive",a["allan_drift"]),("Modèle idéal",a["ideal_sigma"]**2))
    allan.setLogMode(True,True)
    w.page("ON / OFF et stabilité",on,allan)
    for key,label in [("map_power","Puissance relative"),("map_seconds","Temps utile (s)"),("map_sigma","Incertitude")]:
        w.page(label,image_plot(label+" · cellules non observées laissées vides","Abscisse (°)","Ordonnée (°)",
                               a["map_x"],a["map_y"],a[key]))
    return w.summary(d)


def pulsar(main,a=None,report=None,title=None):
    if a is None:
        a,report=load("ac12")
        title="Simulation   /   4 096 tours   ·   P = 0,71452 s   ·   DM = 26 pc·cm⁻³   ·   Δt = 1 ms   ·   phase relative"
    w=Report(main,"Pulsar connu",title)
    phase=a["phase"]
    center=a["frequency_mhz"]
    time=a["time_s"]
    profiles=[(label,a[key]) for label,key in [("Corrigé","profile"),("Avant correction","raw_profile"),
                     ("Période témoin","wrong_profile"),("Référence","reference_profile")] if key in a]
    average=lines("Profil replié","Phase (tour)","Puissance relative",phase,*profiles)
    average.getPlotItem().legend.setOffset((-15,15))
    bands=lines("Sous-bandes disjointes","Phase (tour)","Puissance relative",phase,
                ("Bande 1",a["subbands"][0]),("Bande 2",a["subbands"][1]))
    waterfall=image_plot("Sous-intégrations","Phase (tour)","Temps (s)",phase,time,a["phase_time"])
    freq=image_plot("Canaux après dédispersion","Phase (tour)","Fréquence (MHz)",phase,center,a["phase_frequency"])
    w.page("Contrôle",average,bands,waterfall,freq)
    halves=lines("Deux moitiés","Phase (tour)","Puissance relative",phase,
                 ("Première",a["halves"][0]),("Seconde",a["halves"][1]))
    coverage=lines("Poids accumulés","Phase (tour)","Poids",phase,("Couverture",a["coverage"]))
    w.page("Temps utile",halves,coverage)
    if "wrong_time" in a:
        offset=1.e6*(report["wrong_period_s"]-report["period_s"])
        w.page("Erreur de période",image_plot(f"Période témoin {offset:+g} µs","Phase (tour)","Temps (s)",phase,time,a["wrong_time"]),
               lines("Décalage par sous-intégration","Temps (s)","Décalage (ms)",time,("Écart",a["shifts_ms"])))
    if "raw_frequency" in a:
        w.page("Dispersion",image_plot("Sans correction","Phase (tour)","Fréquence (MHz)",phase,center,a["raw_frequency"]),
               lines("Retard par canal","Fréquence (MHz)","Temps (ms)",center,("Retard",a["delay_ms"])))
    if "two_turns" in a:
        w.page("Deux tours",lines("Profil périodique","Phase (tours)","Puissance relative",
               np.r_[phase,phase+1],("Profil",a["two_turns"])))
    if "gap_s" in a or "gaps_s" in a:
        cov=lines("Couverture temporelle","Temps (s)","Poids",time,("Couverture",a["time_coverage"]))
        gaps=a["gaps_s"] if "gaps_s" in a else [a["gap_s"]]
        for gap in gaps[:256]:
            cov.addItem(pg.LinearRegionItem(gap,movable=False,brush=(255,157,173,100)))
        if len(gaps)>256:
            cov.setTitle(f"{len(gaps)} pertes · les 256 premières sont surlignées")
        w.page("Masques",cov,lines("Interférences par canal","Fréquence (MHz)","Exclu",center,("Masque",a["channel_mask"].astype(float))))
    if "smear_ms" in a:
        w.page("Résolution",lines("Étalement intracanaux","Fréquence (MHz)","Temps (ms)",center,
             ("Étalement",a["smear_ms"])))
    if "local_search" in report:
        search=report["local_search"]
        w.page("Période",lines("Sélection sur la première moitié","Période (s)","Excès du maximum",
                              search["periods_s"],("Score",search["scores"])))
    return w.summary(report)


def background(main,job,display):
    task=Task(main,job)
    main.jobs.append(task)
    main.notice.setText("Calcul en cours sur la voie large bande")
    def success(value):
        main.notice.setText("Calcul terminé")
        main.guard(lambda:display(value))
    task.result.connect(success)
    task.problem.connect(lambda text:main.notice.setText("⚠ "+text))
    task.finished.connect(lambda:main.jobs.remove(task))
    task.start()


def publish_selection(main,f,name,settings,row,arrays,context=None):
    # L'extrait est autonome, y compris si l'opérateur a sélectionné une autre source.
    path=main.sessions/(name+"-"+uuid4().hex[:12])
    with Writer(path,context or main.context()) as w:
        w.write(f)
    reader=Reader(path)
    reader.save_analysis({"product":"A","segment_id":f.segment,**settings},
                         {"start_s":f.t0,"end_s":f.t0+f.count/f.fs,
                          "center_hz_effective":f.center,**row},arrays)
    return path


def radiometry(main):
    from .continuum import power_series,on_off_on
    f=main.selection()
    dt=max(.001,min(.1,f.count/f.fs/60))
    s=power_series(f,seconds=dt)
    if len(s.time_s)<9:
        raise ValueError("Élargissez la sélection temporelle")
    w=Report(main,"Puissance large bande de A",f"{main.mode}   /   Mesure relative   ·   {s.bandwidth_hz:g} Hz   ·   sélectionnez les trois plateaux en évitant les mouvements.")
    p=lines("Déplacer les limites des zones ON, OFF et ON","Temps (s)","Puissance (FS)",
            s.time_s,("Puissance",s.power))
    zones=[]
    for j in range(3):
        a,b=np.quantile(s.time_s,[j/3+.025,(j+1)/3-.025])
        zone=pg.LinearRegionItem((a,b),brush=(53,211,182,45) if j!=1 else (255,204,120,40))
        zones.append(zone)
        p.addItem(zone)
    button=W.QPushButton("Mesurer et exporter les plateaux ON – OFF – ON")
    out=W.QLabel("Les limites indiquent les intervalles utilisés. Les autres points sont exclus.")
    out.setWordWrap(True)
    context=main.context()
    def measure():
        labels=np.full(len(s.time_s),-1)
        prev=-np.inf
        for i,zone in enumerate(zones):
            low,high=zone.getRegion()
            if low<prev:
                raise ValueError("Plateaux superposés ou dans le désordre")
            labels[(s.time_s>=low)&(s.time_s<=high)]=1-i%2
            prev=high
        result=on_off_on(s,labels)
        if result.get("y") is None:
            raise ValueError(str(result.get("reason","Plateaux incompatibles")))
        path=publish_selection(main,f,"continuum",dict(seconds=dt,labels=labels.tolist()),
                         dict(qualification="Relative, contrôle instrumental requis",**result),
                         dict(time_s=s.time_s,power_FS=s.power,valid=s.valid),context)
        gain="gain fixe vérifié" if result["gain_verified"] else "gain non qualifié"
        level=f"{result['db']:.4g} dB" if result['db'] is not None else "dB indisponible"
        out.setText(f"Y = {result['y']:.6g}   ·   excès = {100*result['excess']:.4g} %   ·   {level}   ·   {gain}   ·   {path.name}")
    def apply():
        try:
            measure()
        except Exception as exc:
            out.setText(str(exc))
    button.clicked.connect(apply)
    w.page("Plateaux",p)
    from .continuum import stability
    if s.valid.any() and s.power[s.valid].mean()>0:
        scale=2**np.arange(int(np.log2(len(s.time_s))))
        stats=stability(s,scale)
        curve=lines("Stabilité de la puissance relative","Intégration (s)","Écart-type",stats["tau_s"],
                    ("Dispersion",stats["dispersion"]),("Allan",np.sqrt(stats["allan"])),
                    ("Idéal",stats["ideal_sigma"]))
        curve.setLogMode(True,True)
        w.page("Stabilité",curve)
    w.layout().addWidget(button)
    w.layout().addWidget(out)
    w.show()
    return w

def spectroscopy(main):
    a,d=load("ac11")
    w=Report(main,"Raie H I et échos lunaires",
        "Simulation   /   Convention radio   ·   Référentiel topocentrique   ·   Niveaux relatifs   ·   Aucun temps de vol déduit")
    x=a["hi_hz"]-1420405751.77
    hi=lines("Hydrogène neutre · correction de bande","Écart à la fréquence de repos (Hz)","(ON − OFF) / OFF",x,
        ("Injection",a["hi_line"]),("Avec bruit",a["hi_noisy"]))
    velocity=lines("Vitesse radio","Vitesse topocentrique (km/s)","Excès relatif",a["hi_velocity_kms"],("Raie",a["hi_line"]))
    w.page("Raie à 21 cm",hi,velocity)
    w.page("Bande",lines("Signal et référence","Écart en Hz","Puissance relative",x,("ON",np.where(a["hi_mask"],np.nan,a["hi_on"])),("OFF",np.where(a["hi_mask"],np.nan,a["hi_off"]))),
           lines("Incertitude par canal","Écart en Hz","Écart-type",x,("Incertitude",a["hi_sigma"])))
    echo=lines("Échos de même intégrale","Fréquence (Hz)","Densité relative",a["echo_hz"],
               ("10 Hz",a["echo10"]),("40 Hz",a["echo40"]))
    noisy=lines("Échos avec bruit","Fréquence (Hz)","Densité relative",a["echo_hz"],
                ("10 Hz",a["echo10_noisy"]),("40 Hz",a["echo40_noisy"]))
    w.page("Échos EME",echo,noisy)
    return w.summary(d)


def average_spectrum(frame,cfg):
    n=cfg.a.n
    count=frame.count//n
    if not count:
        raise ValueError("Élargir la sélection temporelle à une FFT A au minimum")
    raw=frame.iq[:count*n].reshape(-1,n)
    hz=cfg.a.grid(frame.fs)[0]
    return hz,cfg.a.power(raw,frame.fs).mean(axis=0)


def reference_off(main):
    f=main.selection()
    main.off_frame=(f,main.cfg.a,main.rf)
    main.notice.setText(f"Référence OFF · IQ [{f.first}, {f.end}[ · {f.fs:g} éch/s")


def analyse_line(main,hydrogen):
    from .spectroscopy import hi_line,echo,HI_REST
    f=main.selection()
    hz,p=average_spectrum(f,main.cfg)
    reference=None
    key="H I" if hydrogen else "Écho"
    if hydrogen:
        if not hasattr(main,'off_frame'):
            raise ValueError("Sélectionnez une référence OFF dans A et mémorisez-la")
        ref,cfg,rf=main.off_frame
        if (rf!=main.rf or cfg!=main.cfg.a or ref.gain!=f.gain or f.fs!=ref.fs
                or f.center!=ref.center or f.center is None or f.meta.get("agc") or ref.meta.get("agc")):
            raise ValueError("Accord, bande, gain ou FFT incompatibles")
        if f.identity==ref.identity and f.first<ref.end and f.end>ref.first:
            raise ValueError("Séparer les plateaux ON et OFF")
        hz=main.rf.sky(hz)
        reference=average_spectrum(ref,main.cfg)[1]
        if hz[0]>hz[-1]:
            hz,p,reference=hz[::-1],p[::-1],reference[::-1]
    center=main.pick["a_hz"] if not hydrogen else main.pick["sky_hz"]
    default=(hz[-1]-hz[0])/10
    width,ok=W.QInputDialog.getDouble(main,key,f"Demi-largeur du signal autour de {center:.4f} Hz",default,1e-6,1e12,5)
    if not ok:
        return
    band=(center-width,center+width)
    arrays={"hz":hz,"power_FS_Hz":p}
    if hydrogen:
        result,net=hi_line(hz,p,reference,band=band)
        arrays["off_FS_Hz"]=reference
        result["off_first"]=str(ref.first)
        result["off_end"]=str(ref.end)
        result["off_session"]=ref.session
    else:
        result,net=echo(hz,p,band=band)
    arrays["net"]=net
    settings={"band_hz":band,"fft":vars(main.cfg.a),"rf":vars(main.rf),"hydrogen":hydrogen}
    path=publish_selection(main,f,"HI" if hydrogen else "EME",settings,result,arrays)
    w=Report(main,key,f"{main.mode}  ·  Mesure relative  ·  {path.name}  ·  Vérifier la stabilité du gain et le modèle RF")
    w.page("Profil",lines(key,"Fréquence (Hz)","Excès relatif" if hydrogen else "FS/Hz",hz,("Profil",net)))
    if hydrogen:
        w.page("Vitesse",lines("Convention radio","Vitesse topocentrique (km/s)","Excès relatif",
                              299792.458*(1-hz/HI_REST),("Profil",net)))
    return w.summary(result)


def import_echo(main):
    from .echo_ui import EchoJournal
    from .spectroscopy import import_wsjt
    file=W.QFileDialog.getOpenFileName(main,"WSJT-X Echo · lignes de cycles ou MFSK")[0]
    if not file:
        return
    date,ok=W.QInputDialog.getText(main,"Époque de mesure","Date UTC (AAAA-MM-JJ)")
    if ok:
        w=EchoJournal(main,import_wsjt(file,date))
        w.show()
        return w


def install(main):
    menu=main.menuBar().addMenu("Mesures")
    for title,fn in [("Puissance A et plateaux ON – OFF – ON…",radiometry),
                     ("Température de réception sur charges…",hot_cold_dialog),
                     ("Ajuster des transits CSV…",transit_table),
                     ("Mémoriser la référence OFF de A",reference_off),
                     ("Raie H I sur la sélection ON…",lambda m:analyse_line(m,True)),
                     ("Écho sur la sélection A…",lambda m:analyse_line(m,False)),
                     ("Importer un journal Echo…",import_echo),
                     ("Exporter la sélection A en SIGPROC…",export_bank),
                     ("Replier la sélection A…",lambda m:fold_input(m,False)),
                     ("Replier un fichier SIGPROC…",lambda m:fold_input(m,True))]:
        main.action(menu,title,lambda fn=fn:fn(main))
    menu.addSeparator()
    for title,fn in [("Simulation · continuum, transits et carte",continuum),
                     ("Simulation · raie H I et échos",spectroscopy),
                     ("Simulation · pulsar et contrôles",pulsar)]:
        main.action(menu,title,lambda fn=fn:fn(main))

def hot_cold_dialog(main):
    from .continuum import hot_cold
    from .storage import publish
    dlg=W.QDialog(main)
    dlg.setWindowTitle("Calibration · méthode du facteur Y")
    form=W.QFormLayout(dlg)
    form.addRow(W.QLabel("Renseigner les mesures à gain fixe et leurs incertitudes indépendantes."))
    inputs=[]
    for label in ("Puissance chaude (FS)","Puissance froide (FS)","Charge chaude (K)","Charge froide (K)"):
        line=W.QHBoxLayout()
        x,s=W.QLineEdit(),W.QLineEdit()
        x.setPlaceholderText("Mesure")
        s.setPlaceholderText("Incertitude type")
        inputs.append((x,s))
        line.addWidget(x)
        line.addWidget(s)
        form.addRow(label,line)
    source=W.QLineEdit()
    form.addRow("Source, chaîne, date et gain",source)
    controls(dlg,form)
    if not dlg.exec_():
        return
    if not source.text().strip():
        raise ValueError("Origine des charges requise")
    values,sigma=zip(*[(float(x.text().replace(',','.')),float(s.text().replace(',','.'))) for x,s in inputs])
    d=hot_cold(*values,sigma_hot=sigma[0],sigma_cold=sigma[1],sigma_hot_k=sigma[2],sigma_cold_k=sigma[3],
               metadata={"source":source.text(),"states":["hot","cold"]})
    path=main.sessions/("charges-"+uuid4().hex[:12]+".json")
    publish(path,dict(schema="hot_cold/1.0",provenance="manual",result=d))
    w=Report(main,"Récepteur",f"Y = {d['y']:.6g}   ·   T = {d['trx_k']:.4g} ± {d['uncertainty_k']:.4g} K   ·   {path.name}")
    return w.summary(d)


def transit_table(main):
    from .continuum import transit,contamination
    file=W.QFileDialog.getOpenFileName(main,"CSV · angle en degrés puis puissances linéaires des scans, séparateur virgule, première ligne d’entêtes",filter="Tableau (*.csv)")[0]
    if not file:
        return
    x,*scans=np.loadtxt(file,delimiter=",",skiprows=1,unpack=True,ndmin=2)
    if len(scans)<1:
        raise ValueError("Fournir au moins une coupe par angle")
    exclude=None
    if len(scans)>=3:
        flags=contamination(scans)
        if W.QMessageBox.question(main,"Exclusions",f"Écarter les {int(flags.sum())} écarts interpassages proposés ?")==W.QMessageBox.Yes:
            exclude=flags
    result,data=transit(x,scans,excluded=exclude)
    w=Report(main,"Transit importé",f"{Path(file).name}   ·   centre {result['center_deg']:.5g}°   ·   largeur {result['fwhm_deg']:.5g}°")
    w.page("Profil",lines("Passages combinés","Écart angulaire (°)","Puissance relative",x,
                ("Mesures",data["combined"]),("Modèle",data["fitted"]),("Fond",data["background"])),
                lines("Résidus","Écart angulaire (°)","Puissance relative",x,("Écart",data["residual"])))
    return w.summary(result)
