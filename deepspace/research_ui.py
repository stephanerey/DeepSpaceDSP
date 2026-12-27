"""Outils de contrôle des porteuses. Aucun seuil global implicite."""
from dataclasses import replace
import json
from uuid import uuid4

import numpy as np
from PyQt5 import QtCore as C, QtWidgets as W
import pyqtgraph as pg

from .candidate import examine
from .model import RF
from .dialogs import controls
from .storage import Reader,Writer


def db(x):
    return 10*np.log10(np.maximum(1e-30,x))


def plot(label,xlabel='Temps (s)',ylabel='dBFS/Hz'):
    widget=pg.PlotWidget(background="#071522",title=label)
    widget.setLabel("bottom",xlabel)
    widget.setLabel("left",ylabel)
    widget.showGrid(x=True,y=True,alpha=.25)
    widget.addLegend(brush=pg.mkBrush(7,21,34,217),labelTextColor="#c5e0ee")
    return widget


def reference_window(main):
    from .gui import ROOT
    path=ROOT/"proof/ac05.npz"
    if not path.exists():
        raise ValueError("Exécuter python -m deepspace.reference")
    with np.load(path,allow_pickle=False) as arrays:
        window=W.QDialog(main)
        window.resize(980,710)
        window.setWindowTitle("DSN · Injection de deux heures · mesure locale")
        layout=W.QVBoxLayout(window)
        layout.addWidget(W.QLabel("Simulation  /  2 kéch/s    ·    3 600 FFT rectangulaires de 2 s    ·    −8 dB par bin en espérance"))
        p=plot("Spectres cumulés autour du résidu nul","Résidu (Hz)","Puissance / bruit attendu")
        q=plot("Convergence au bin fixé avant l’injection","Temps utile (min)","Score Z local")
        layout.addWidget(p)
        layout.addWidget(q)
        for label,key,color in [("Fixe","fixed_120hz","#ffcc78"),("Inversée","wrong_minus_0.02","#ff9dad"),
                                ("Bruit seul","noise_only","#7a95ae"),("Exacte","corrected","#39d5e4")]:
            p.plot(arrays['frequency_hz'],arrays[key],pen=color,name=label)
            q.plot(arrays["seconds"]/60,arrays["z_"+key],pen=color,name=label)
        p.setXRange(-20,20)
        layout.addWidget(W.QLabel("Référence locale uniquement. Le bruit témoin est commun à l’injection."))
        main.windows.append(window)
        window.show()
        return window


def present(main,reader,index=-1):
    r=reader.results()[index]
    root=reader.path
    path=(root/r["data"]).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Tableau externe à la session")
    s=next(a for a in reader.analyses() if a['analysis_id']==r['analysis_id'])
    dlg=W.QDialog(main)
    dlg.setWindowTitle("Recherche    /    "+r["qualification"])
    dlg.resize(1000,700)
    form=W.QVBoxLayout(dlg)
    form.addWidget(W.QLabel(f"{r['qualification']}    ·    {r['grid_trials']} essais    ·    {r['used_s']:.3f} s utiles"))
    form.addWidget(W.QLabel(f"Résidu {r['residual_hz']:+.5g} Hz    ·    pente {r['drift_hz_s']:+.6g} Hz/s    ·    ENBW {r['enbw_hz']:.4g} Hz    ·    grille de sélection sans pondération"))
    tabs=W.QTabWidget()
    form.addWidget(tabs)
    with np.load(path,allow_pickle=False) as a:
        heat=pg.PlotWidget(background="#071522",title="Score local · résidu en Hz × pente en Hz/s")
        im=pg.ImageItem(a["score"],axisOrder="row-major")
        im.setLookupTable(pg.colormap.get("viridis").getLookupTable())
        heat.addItem(im)
        x,y=a['grid_hz'],a['slopes']
        dx=x[1]-x[0] if len(x)>1 else r['peak']['bin_hz']
        dy=y[1]-y[0] if len(y)>1 else 1.
        im.setRect(C.QRectF(x[0]-dx/2,y[0]-dy/2,len(x)*dx,len(y)*dy))
        heat.setLabel('left','Pente résiduelle',units="Hz/s")
        heat.setLabel('bottom','Fréquence résiduelle',units="Hz")
        heat.plot([r['residual_hz']],[r['drift_hz_s']],symbol='o',symbolBrush=None,symbolPen='w',symbolSize=16)
        tabs.addTab(heat,"Carte")
        p=plot("Réductions à résolution commune · puissances linéaires avant conversion","Fréquence (Hz)")
        p.getPlotItem().legend.setOffset((16,-16))
        for key,label,color in [("fixed","Extraction fixe","#ffcc78"),("wrong","Pente témoin","#ff9dad"),("corrected","Loi testée","#39d5e4")]:
            p.plot(a['hz'],db(a[key]),pen=color,name=label)
        if "off" in a:
            p.plot(a["hz"],db(a["off"]),pen="#ccabff",name="Direction OFF")
        tabs.addTab(p,"Témoins")
        if "off" in a and "on_minus_off" in a:
            p=plot("Surplus de puissance au pointage ON","Résidu (Hz)","ON − OFF (FS/Hz)")
            p.plot(a["hz"],a["on_minus_off"],pen="#74e5b9")
            p.addLine(y=0,pen="#ffcc78")
            tabs.addTab(p,"ON − OFF")
        if r.get("control_status"):
            msg=W.QLabel(str(r["control_status"]))
            msg.setWordWrap(True)
            form.addWidget(msg)
        p=plot("Correction moins extraction fixe","Fréquence (Hz)","Écart (FS/Hz)")
        p.plot(a['hz'],a['difference'],pen="#74e5b9")
        tabs.addTab(p,"Différence")
        from .history_plot import add_history_tabs
        add_history_tabs(tabs, reader, r, a, plot)
        p=plot("Pistes visibles · branche indépendante de la détection",ylabel="Résidu (Hz)")
        tracks=a["tracks"]
        for ident in np.unique(tracks[:,1])[:20]:
            path_rows=tracks[tracks[:,1]==ident]
            p.plot(path_rows[:,0],path_rows[:,2],pen=pg.intColor(int(ident)),name=f"Piste {int(ident)}")
        for code,color in [(2,"#ffcc78"),(4,"#ff9dad")]:
            subset=tracks[tracks[:,5]==code]
            if len(subset):
                p.plot(subset[:,0],subset[:,2],pen=None,symbol="x",symbolPen=color,name=r["visible_states"][code])
        tabs.addTab(p,"Pistes")
        p=plot("Parasites · suggestions sans altération des IQ","Résidu (Hz)","Fraction")
        p.plot(a["hz"],a["occupancy"],pen="#39d5e4",name="Occupation")
        p.plot(a["hz"],a["suggested_mask"].mean(axis=0),pen="#ff9dad",name="Exclusion suggérée")
        tabs.addTab(p,"Masques")
        details=W.QPlainTextEdit(json.dumps(dict(result=r,analysis=s),ensure_ascii=False,indent=2))
        details.setReadOnly(True)
        tabs.addTab(details,"Fiche")
    return_button=W.QPushButton("Retrouver les IQ dans A et B")
    def replay():
        from .dsp import Config
        used=s['used'][0]
        main.replay(root,int(used['source_start']),int(used['source_end_exclusive']),Config.load(s['processing']))
        dlg.close()
    return_button.clicked.connect(lambda:main.guard(replay))
    form.addWidget(return_button)
    form.addWidget(W.QLabel(str(path.parent.relative_to(root))))
    main.windows.append(dlg)
    dlg.show()
    return dlg


class Task(C.QThread):
    result=C.pyqtSignal(object)
    problem=C.pyqtSignal(str)

    def __init__(self,parent,job):
        super().__init__(parent)
        self.job=job

    def run(self):
        try:
            self.result.emit(self.job())
        except Exception as exc:
            self.problem.emit(str(exc))


def load_off(name, frame, selection_count):
    """Le lecteur contrôle le manifeste et les empreintes avant la première paire."""
    witness=Reader(name)
    if witness.incomplete or witness.session==frame.session:
        raise ValueError("Le témoin doit être une autre session close")
    first=next(witness.frames("A"),None)
    if first is None:
        raise ValueError("Session OFF sans IQ de la voie A")
    x=witness.extract(first.first, first.first+selection_count, segment=first.segment)
    rf=witness.context.get("rf") or {}
    chain=rf.get("chain",[(x["lo_hz"],x["sign"]) for x in rf.get("lo_chain",[])])
    conversion=RF(first.center,tuple(tuple(pair) for pair in chain),
                  rf.get("sigma",rf.get("spectrum_sign",1)),rf.get("upstream",rf.get("upstream_translation_hz",0)))
    meta={**first.meta,"target":witness.context.get("target"),"provenance":witness.manifest["provenance"]}
    return replace(first,iq=x,meta=meta),conversion


def run(main):
    p=main.pipe
    if main.mode in ("Relecture F","Relecture B"):
        raise ValueError("Les témoins exigent la voie A")
    f=p.last
    if f is None:
        raise ValueError("Flux indisponible")
    dlg=W.QDialog(main)
    dlg.setWindowTitle("Recherche résiduelle · extrait A")
    form=W.QFormLayout(dlg)
    choose=W.QCheckBox("Utiliser le rectangle sélectionné")
    choose.setEnabled(main.pick is not None)
    choose.setChecked(main.pick is not None)
    form.addRow(choose)
    duration=W.QDoubleSpinBox()
    duration.setRange(.01,7200.)
    duration.setValue(20.)
    form.addRow("Dernières secondes reçues",duration)
    half=W.QDoubleSpinBox()
    half.setRange(.001,1e6)
    half.setDecimals(4)
    half.setValue(100.)
    form.addRow("Résidu ± Hz",half)
    step=W.QDoubleSpinBox()
    step.setDecimals(7)
    step.setRange(.0000001,1e3)
    step.setValue(f.fs/main.cfg.factor/main.cfg.b.n/20)
    form.addRow("Pas en Hz/s · 11 pentes autour de 0",step)
    holdout=W.QCheckBox("Réserver la deuxième moitié au contrôle du couple figé")
    holdout.setChecked(True)
    form.addRow(holdout)
    off_file=W.QLineEdit()
    off_file.setPlaceholderText("Facultatif · session.json, autre pointage")
    pick=W.QPushButton("Parcourir…")
    def select_off():
        name=W.QFileDialog.getOpenFileName(dlg,"Session OFF",str(main.sessions),"Session (session.json)")[0]
        if name:
            off_file.setText(name)
    pick.clicked.connect(select_off)
    row=W.QHBoxLayout()
    row.addWidget(off_file)
    row.addWidget(pick)
    form.addRow("Direction OFF · A",row)
    form.addRow(W.QLabel("Le témoin commence au premier IQ de la session OFF et couvre la sélection ON."))
    chunk=W.QDoubleSpinBox()
    chunk.setRange(.1,3600)
    chunk.setValue(60)
    form.addRow("Tronçon en s",chunk)
    weights=W.QLineEdit("{}")
    form.addRow('Poids des spectres · JSON {"0": 0.5}',weights)
    form.addRow(W.QLabel("Estimation hors recouvrement, 11 FFT par fenêtre et trois réductions témoins.\n"
                           "Les poids affectent les spectres comparés. La grille reste non pondérée."))
    controls(dlg,form)
    if not dlg.exec_():
        return
    if choose.isChecked():
        f=main.selection()
    else:
        start=max(f.origin,f.end-round(f.fs*duration.value()))
        if main.reader:
            start=max(start,int(next(part for part in main.reader.parts if part['product']=='A')['source_start']))
            x=main.reader.extract(start,f.end,segment=f.segment)
        else:
            x=p.extract(start,f.end,f.segment)
        f=replace(f,iq=x,first=start)
    cfg,rf,ctx=main.cfg,main.rf,main.context()
    args=dict(weights={int(k):float(v) for k,v in json.loads(weights.text()).items()},chunk_s=chunk.value(),
              slopes=np.arange(-5,6)*step.value(),span_hz=half.value(),holdout=holdout.isChecked())
    reader=main.reader
    sessions=main.sessions
    off_path=off_file.text().strip()
    if off_path:
        f=replace(f,meta={**f.meta,"target":ctx.get("target"),"provenance":ctx.get("provenance")})
    def job():
        if off_path:
            count=f.count//2 if args["holdout"] else f.count
            args["off"],args["off_rf"]=load_off(off_path,f,count)
        settings,report,data=examine(f,cfg,rf,**args)
        if reader and sessions in reader.path.parents and not reader.incomplete:
            r=reader
        else:
            path=sessions/("recherche-"+uuid4().hex[:12])
            with Writer(path,ctx) as w:
                w.write(f)
            r=Reader(path)
        r.save_analysis(settings,dict(report,target=ctx['target']),data)
        return r
    task=Task(main,job)
    main.jobs.append(task)
    main.notice.setText("Analyse en cours · les vues restent disponibles")
    def published(r):
        main.notice.setText(f"Fiche et témoins enregistrés · {r.path.name}")
        main.guard(lambda:present(main,r))
    task.result.connect(published)
    task.problem.connect(lambda text:main.notice.setText("⚠ "+text))
    task.finished.connect(lambda:main.jobs.remove(task))
    task.start()

def reopen(main):
    if not main.reader:
        raise ValueError("Ouvrez la session de la fiche")
    records=main.reader.results()
    choices={f"{i+1}  ·  {item['analysis_id']}  ·  {item['used_s']:.3f} s":i
             for i,item in enumerate(records) if "grid_trials" in item}
    if not choices:
        raise ValueError("Aucune fiche de recherche dans cette session")
    label,ok=W.QInputDialog.getItem(main,"Résultats liés","Choisir une fiche",list(choices),0,False)
    if ok:
        present(main,main.reader,choices[label])


def reduction(main):
    from .integration import reduce_session
    from .history_plot import add_integration_history, integration_history
    r=main.reader
    cfg=main.cfg
    if not r or main.sessions not in r.path.parents or main.mode!="Relecture A" or r.incomplete:
        raise ValueError("Ouvrez une capture A close du dossier sessions")
    if main.jobs:
        raise ValueError("Calcul en cours")
    weights,ok=W.QInputDialog.getText(main,"Reprise depuis le dernier tronçon valide",
            'Poids par minute depuis le début, 0 exclut le tronçon. Exemple {"2": 0}',text='{}')
    if not ok:
        return
    weights={int(k):float(v) for k,v in json.loads(weights).items()}
    def compute():
        job=reduce_session(r,cfg,r.path/"checkpoint")
        result=job.reduce(weights=weights)
        if not result.count:
            raise ValueError("Aucune fenêtre utile")
        history,data=integration_history(r,job,result)
        analysis=job.save(r,weights=weights)
        return job,result,analysis,history,data
    def show(output):
        job,result,analysis,history,data=output
        dlg=W.QDialog(main)
        dlg.resize(940,680)
        dlg.setWindowTitle("Intégration longue · "+analysis)
        form=W.QVBoxLayout(dlg)
        form.addWidget(W.QLabel(f"Reprise à {job.resumed_at}   ·   {result.count} FFT   ·   {result.useful_s:.3f} s utiles   ·   {result.rejected_s:.3f} s rejetées"))
        p=plot("Puissance moyenne de B","Résidu (Hz)")
        p.plot(result.hz,db(result.psd),pen="#39d5e4",name="Cumul")
        form.addWidget(p)
        add_integration_history(form, history, data, plot)
        combo=W.QComboBox()
        for c in result.chunks:
            combo.addItem(f"Tronçon {c.number} · {c.t0:.3f} à {c.t1:.3f} s  ·  poids {c.weight:.2f}  ·  bruit {c.noise:.3g} FS/Hz  ·  {c.quality.get('lost_pairs',0)} paires perdues")
        trace=p.plot(pen="#ffcc78",name="Tronçon")
        def update(idx):
            c=result.chunks[idx]
            trace.setData(result.hz,db(c.psd))
            combo.setToolTip(str(c.quality))
        combo.currentIndexChanged.connect(update)
        update(0)
        form.addWidget(combo)
        main.windows.append(dlg)
        dlg.show()
        main.notice.setText(f"Nouvelle intégration publiée · {analysis[:8]}")
    task=Task(main,compute)
    main.jobs.append(task)
    main.notice.setText("Intégration et points de reprise en cours")
    task.result.connect(lambda output:main.guard(lambda:show(output)))
    task.problem.connect(lambda text:main.notice.setText("⚠ "+text))
    task.finished.connect(lambda:main.jobs.remove(task))
    task.start()

def inject_campaign(main):
    """Le plan et les témoins sont choisis avant le premier calcul."""
    from pathlib import Path
    from .recovery import campaign
    if not main.reader or main.reader.incomplete:
        raise ValueError("Ouvrez une session close pour lancer le plan de récupération")
    if main.jobs:
        raise ValueError("Terminez d’abord la réduction en cours")
    name=W.QFileDialog.getOpenFileName(main,"Plan D13 · voir docs/work/AC07.md",
                                      str(main.sessions),"Plan JSON (*.json)")[0]
    if not name:
        return
    plan=json.loads(Path(name).read_text(encoding="utf-8-sig"))
    source=main.reader.path
    out=main.sessions/("injections-"+uuid4().hex[:12])
    task=Task(main,lambda:campaign(source,plan,out))
    main.jobs.append(task)
    main.notice.setText("D13 en cours · les injections restent séparées de la capture")
    def finished(report):
        status="qualifiée pour ce plan" if report["qualified"] else "non qualifiée"
        valid=report["validation"]
        main.notice.setText(f"D13 · {status} · {valid['exceedances']} / {valid['n']} témoins · {out.name}")
        main.show_text("D13 · Simulation",str(out)+"\n\n"+json.dumps(report,indent=2,ensure_ascii=False))
    task.result.connect(lambda report:main.guard(lambda:finished(report)))
    task.problem.connect(lambda text:main.notice.setText("⚠ "+text))
    task.finished.connect(lambda:main.jobs.remove(task))
    task.start()
