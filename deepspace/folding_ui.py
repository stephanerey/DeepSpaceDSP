"""Réglages de phase et sauvegarde des contrôles de repliement."""
from uuid import uuid4
import json

import numpy as np
from PyQt5 import QtWidgets as W
from .dialogs import controls
from .filterbank import channelize,read_fil,write_fil
from .folding import analyse
from .pulsar import Model
from .storage import publish


def _entry(form,label,default):
    edit=W.QLineEdit(str(default))
    form.addRow(label,edit)
    return edit


def _axes(form):
    channels=W.QComboBox()
    channels.addItems(["32","64","128","256","512","1024","2048"])
    channels.setCurrentText("256")
    form.addRow("Canaux FFT",channels)
    average=W.QSpinBox()
    average.setRange(1,65536)
    form.addRow("Spectres par puissance",average)
    return channels,average


def export_bank(main):
    from .astro_ui import background
    frame=main.selection()
    rf=main.rf
    dlg=W.QDialog(main)
    dlg.setWindowTitle("Exporter les puissances SIGPROC")
    form=W.QFormLayout(dlg)
    ch,avg=_axes(form)
    form.addRow(W.QLabel("Conserver ensemble le fichier .fil et son compagnon de poids."))
    controls(dlg,form)
    if not dlg.exec_():
        return
    path=W.QFileDialog.getSaveFileName(main,"Nouveau fichier SIGPROC",str(main.sessions/"selection.fil"),
                                       "SIGPROC (*.fil)")[0]
    if path:
        count,n=int(ch.currentText()),avg.value()
        def save():
            return write_fil(path,channelize(frame,count,n,rf))
        background(main,save,lambda file:main.notice.setText(f"Puissances et poids enregistrés · {file}"))


def fold_input(main,from_file):
    from .astro_ui import background,pulsar
    from .ephemeris import load_catalog,prepare
    if from_file:
        path=W.QFileDialog.getOpenFileName(main,"Puissances par canal",filter="SIGPROC (*.fil)")[0]
        if not path:
            return
    else:
        frame,rf=main.selection(),main.rf
    dlg=W.QDialog(main)
    dlg.setWindowTitle("Pulsar connu · modèle et témoins")
    form=W.QFormLayout(dlg)
    if not from_file:
        channels,average=_axes(form)
    predictions={}
    choose=W.QComboBox()
    choose.addItem("Période apparente · phase relative")
    load=W.QPushButton("Catalogue…")
    line=W.QHBoxLayout()
    line.addWidget(choose)
    line.addWidget(load)
    form.addRow("Prédiction",line)
    site=_entry(form,"Site d’observation","")
    utc=W.QCheckBox("MJD de la première puissance confirmé en UTC au site")
    form.addRow(utc)
    excluded=_entry(form,"Canaux exclus · indices dès zéro","[]")
    lost=_entry(form,"Lacunes · paires de lignes [début, fin[","[]")
    excluded.setToolTip("Exemple sur 256 canaux · [73]")
    lost.setToolTip("Exemple de la ligne 1200 à 1209 · [[1200,1210]]")
    period=_entry(form,"Période apparente (s)",.71452)
    dm=_entry(form,"Dispersion (pc cm⁻³)",26)
    local=_entry(form,"Pas d’affinage (µs, 0 désactive)",0)
    offset=_entry(form,"Écart de période témoin (µs)",5)
    bins=W.QComboBox()
    bins.addItems(["32","64","128","256","512","1024"])
    bins.setCurrentText("256")
    form.addRow("Cases de phase",bins)
    subints=W.QSpinBox()
    subints.setRange(2,512)
    subints.setValue(32)
    form.addRow("Sous-intégrations",subints)
    note=W.QLabel()
    note.setWordWrap(True)
    note.setMinimumWidth(420)
    form.addRow(note)
    def refresh():
        absolute=choose.currentIndex()>0
        for widget in [period,dm,local]:
            widget.setEnabled(not absolute)
        site.setEnabled(absolute)
        utc.setEnabled(absolute and from_file)
        if absolute:
            m=predictions[choose.currentText()]
            note.setText(f"{m.name} · modèle au site {m.site} · P {m.period_s:.12g} s · DM {m.dm:g}. "
                         "Vérifier le site à partir de la capture. Une date manquante ou périmée interdit ce mode.")
        else:
            note.setText("Paramètres initiaux de simulation. Pour affiner la période, cinq valeurs sont testées "
                         "sur la première moitié. La seconde contrôle la valeur retenue.")
    def browse():
        name=W.QFileDialog.getOpenFileName(dlg,"Prédictions de site",str(main.home/"docs"/"work"),
                                            "Catalogue JSON (*.json)")[0]
        if name:
            try:
                entries=load_catalog(name)
            except Exception as exc:
                note.setText(str(exc))
                return
            choose.setCurrentIndex(0)
            while choose.count()>1:
                choose.removeItem(1)
            predictions.clear()
            predictions.update(entries)
            choose.addItems(sorted(predictions))
            if predictions:
                choose.setCurrentIndex(1)
    choose.currentIndexChanged.connect(refresh)
    load.clicked.connect(browse)
    refresh()
    controls(dlg,form)
    if not dlg.exec_():
        return
    def number(field):
        return float(field.text().replace(",","."))
    masks=json.loads(excluded.text() or "[]")
    gaps=json.loads(lost.text() or "[]")
    if not isinstance(masks,list) or not isinstance(gaps,list):
        raise ValueError("Listes de canaux et de lacunes attendues")
    catalog_model=predictions.get(choose.currentText())
    model=catalog_model or Model(number(period),number(dm))
    site_id,confirmed=site.text().strip() or None,from_file and utc.isChecked()
    opts=dict(bins=int(bins.currentText()),subints=subints.value(),witness_us=number(offset),
              step_us=0. if catalog_model else number(local))
    if not from_file:
        count,n=int(channels.currentText()),average.value()
    def compute():
        series=read_fil(path) if from_file else channelize(frame,count,n,rf)
        if masks or gaps:
            series=series.masked(channels=masks,gaps=gaps)
        series,prediction,info=prepare(series,model,site=site_id,utc_confirmed=confirmed)
        arrays,report=analyse(series,prediction,info=info,**opts)
        report["user_masks"]=dict(channels=masks,gaps=gaps)
        return arrays,report
    def display(result):
        arrays,report=result
        title=(f"{report['qualification']}   ·   {report['turns_observed']} tours représentés   ·   "
               f"{report['usable_s']:.3f} s utiles   ·   pas {1000*report['dt_s']:.4g} ms")
        window=pulsar(main,arrays,report,title)
        button=W.QPushButton("Enregistrer le profil, les cartes et le modèle")
        window.layout().addWidget(button)
        def save():
            dest=main.sessions/("pulsar-"+uuid4().hex[:12])
            dest.mkdir()
            np.savez_compressed(dest/"profil.npz",**arrays)
            publish(dest/"repliement.json",report)
            if not window.grab().save(str(dest/"controle.png")):
                raise OSError("Échec de la capture du contrôle")
            button.setText("Enregistré · "+str(dest))
            button.setEnabled(False)
        button.clicked.connect(lambda:main.guard(save))
    background(main,compute,display)
