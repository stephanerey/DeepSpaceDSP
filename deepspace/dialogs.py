from dataclasses import replace
from datetime import datetime
import csv
from PyQt5 import QtCore as C, QtWidgets as W
from .dsp import Config,FFT,Law


def box(values, initial=None):
    combo=W.QComboBox()
    combo.addItems([str(v) for v in values])
    if initial is not None:
        combo.setCurrentText(str(initial))
    return combo


def controls(dialog, form):
    buttons=W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)


def processing(parent, cfg, frame, rf=None, *, on_change=None):
    dlg=W.QDialog(parent)
    dlg.setWindowTitle("Traitement · Nouvelle analyse")
    form=W.QFormLayout(dlg)
    state=W.QLabel("Réglages en direct · toute modification du canal B démarre un nouveau cumul.")
    state.setWordWrap(True)
    form.addRow(state)
    modes=["Décalage et pente","Arrêt","Fixe","Table UTC","Facteur Antrack"]
    table=cfg.law.table
    initial_q,initial_slope=cfg.law.q+cfg.law.bias,cfg.law.slope
    if table:
        modes.append("Table en cours")
        (t0,f0),(t1,f1)=table[:2]
        initial_q=float(cfg.law.evaluate(0.)[0]) if cfg.law.valid(0.) else f0
        initial_slope=(f1-f0)/(t1-t0)
    mode=box(modes,"Table en cours" if table else None)
    mode.setObjectName("lawMode")
    q=W.QLineEdit(str(initial_q))
    q.setObjectName("lawOffset")
    unit=box(["Hz","kHz","MHz","GHz"])
    unit.setObjectName("lawUnit")
    row=W.QHBoxLayout()
    row.addWidget(q)
    row.addWidget(unit)
    slope=W.QLineEdit(str(initial_slope))
    slope.setObjectName("lawSlope")
    factor=W.QSpinBox()
    factor.setRange(1,10000)
    factor.setValue(cfg.factor)
    factor.setKeyboardTracking(False)
    form.addRow("Loi sur A",mode)
    if table:
        frequencies=[hz+cfg.law.bias for _,hz in table]
        preview=W.QLabel()
        preview.setObjectName("lawPreview")
        preview.setTextFormat(C.Qt.PlainText)
        preview.setWordWrap(True)
        preview.setText(f"{cfg.law.source} · {len(table)} points\n"
                        f"De {t0:.12g} à {table[-1][0]:.12g} s · "
                        f"de {min(frequencies):.12g} à {max(frequencies):.12g} Hz")
        form.addRow("Table active",preview)
        if not cfg.law.valid(0.):
            q.setToolTip("La table ne couvre pas t = 0. La proposition reprend le premier point.")
        slope.setToolTip("Pente entre les deux premiers points de la table.")
    def update_fields(index):
        q.setEnabled(index in (0,2))
        unit.setEnabled(index in (0,2))
        slope.setEnabled(index==0)
    mode.currentIndexChanged.connect(update_fields)
    update_fields(mode.currentIndex())
    if getattr(parent,"mode","") in ("Relecture F","Relecture B"):
        for control in (mode,q,slope,unit,factor):
            control.setEnabled(False)
            control.setToolTip("Loi et décimation fixes sur ce produit · ouvrir les IQ A pour les modifier")
    form.addRow("Translation à t = 0",row)
    form.addRow("Dérive (Hz/s)",slope)
    form.addRow("Décimation entière",factor)
    ffts=[]
    for name,fft in [('A',cfg.a),('B',cfg.b)]:
        n=W.QSpinBox()
        n.setObjectName(f"fftSize{name}")
        n.setRange(2,2000000)
        n.setValue(fft.n)
        n.setKeyboardTracking(False)
        win=box(["boxcar","hann","blackman"],fft.window)
        pad=box(range(1,9),fft.pad)
        percent=100*fft.overlap/fft.n
        options=sorted({0,25,50,75,percent})
        overlap=box([f"{v:g}" for v in options],f"{percent:g}")
        overlap.setItemData(overlap.currentIndex(),fft.overlap/fft.n)
        line=W.QHBoxLayout()
        for widget in [n,win,pad,overlap]:
            line.addWidget(widget)
        form.addRow(f"{name} · N, fenêtre, ×K/N, recouvrement %",line)
        ffts.append((n,win,pad,overlap))
    dc=W.QCheckBox("Soustraire la moyenne de A par bloc (risque pour le zéro IQ)")
    dc.setChecked(cfg.dc)
    balance=W.QCheckBox("Équilibrer I/Q par bloc sur A")
    balance.setChecked(cfg.balance)
    form.addRow(dc)
    form.addRow(balance)
    imported=None
    def values():
        nonlocal imported
        kind=mode.currentIndex()
        if kind in (0,2):
            offset=float(q.text().replace(',','.'))*1000**unit.currentIndex()
            slope_value=float(slope.text().replace(',','.')) if kind==0 else 0.
            law=cfg.law if kind==0 and not table and offset==initial_q and slope_value==initial_slope else Law(offset,slope_value)
        elif kind==1:
            law=Law()
        elif kind==3 and imported is not None:
            law=imported
        elif kind==3:
            if frame is None:
                raise ValueError("Aucun bloc IQ reçu")
            time=frame.meta.get("time",{})
            if not time.get("utc") or time.get("time_domain")!="utc_qualified":
                raise ValueError("Époque UTC IQ non qualifiée")
            path=W.QFileDialog.getOpenFileName(dlg,"Table CSV · UTC ISO 8601, Hz dans A sans entête")[0]
            if not path:
                return
            with open(path,encoding="utf-8-sig") as file:
                pairs=[]
                for stamp,hz in csv.reader(file):
                    dt=datetime.fromisoformat(stamp)
                    if dt.tzinfo is None:
                        raise ValueError("Fuseau manquant")
                    pairs.append((dt.timestamp(),float(hz)))
            if len(pairs)<2:
                raise ValueError("Deux époques requises")
            anchor=datetime.fromisoformat(time['utc']).timestamp()-(int(time["sample_anchor"])-frame.origin)/frame.fs
            imported=law=Law.utc(pairs,anchor)
        elif kind==4:
            from .sources_ui import pointing_law
            if frame is None:
                raise ValueError("Aucun bloc IQ reçu")
            law=pointing_law(frame, rf)
        else:
            law=cfg.law
        def grid(n,w,p,o):
            ratio=o.currentData()
            overlap=(round(n.value()*ratio) if ratio is not None else
                     n.value()*int(o.currentText())//100)
            return FFT(n.value(),w.currentText(),int(p.currentText()),min(n.value()-1,overlap))
        return Config(law,factor.value(),*(grid(*widgets) for widgets in ffts),
                      dc.isChecked(),balance.isChecked())

    if on_change is None:
        controls(dlg,form)
        return values() if dlg.exec_() else None

    # Les éditions numériques sont regroupées. Le changement de loi ou de
    # grille ne doit pas relancer l'import d'une table déjà choisie.
    timer=C.QTimer(dlg,interval=180,singleShot=True)
    active_mode=mode.currentIndex()
    def restore_mode():
        with C.QSignalBlocker(mode):
            mode.setCurrentIndex(active_mode)
        update_fields(active_mode)
    def commit():
        nonlocal active_mode
        try:
            proposal=values()
            if proposal is None:
                restore_mode()
                state.setText("Import annulé · réglages conservés")
                return
            on_change(proposal)
            active_mode=mode.currentIndex()
            state.setText("Réglages en direct · dernière modification prise en compte")
        except Exception as exc:
            if mode.currentIndex() in (3,4) and mode.currentIndex()!=active_mode:
                restore_mode()
            state.setText(f"Réglage ignoré · {exc}")
    def schedule(*_):
        timer.start()
    def change_mode(index):
        nonlocal imported
        if index==3:
            timer.stop()
            imported=None
            commit()
        else:
            schedule()
    timer.timeout.connect(commit)
    mode.currentIndexChanged.connect(change_mode)
    unit.currentIndexChanged.connect(schedule)
    for editor in (q,slope):
        editor.textEdited.connect(timer.stop)
        editor.editingFinished.connect(schedule)
    factor.valueChanged.connect(schedule)
    for n,win,pad,overlap in ffts:
        n.valueChanged.connect(schedule)
        for choice in (win,pad,overlap):
            choice.currentIndexChanged.connect(schedule)
    for flag in (dc,balance):
        flag.toggled.connect(schedule)
    close=W.QDialogButtonBox(W.QDialogButtonBox.Close)
    close.button(W.QDialogButtonBox.Close).setText("Fermer")
    close.button(W.QDialogButtonBox.Close).setAutoDefault(False)
    close.rejected.connect(dlg.close)
    form.addRow(close)
    dlg.exec_()
    if timer.isActive():
        timer.stop()
        commit()
    dlg.deleteLater()


def raw(parent, path, *, defer=False):
    from .formats import read_raw
    dlg=W.QDialog(parent)
    dlg.setWindowTitle("Déclaration des IQ bruts")
    form=W.QFormLayout(dlg)
    fmt=box(["CF32","CS16"])
    order=box(["IQ","QI"])
    endian=box(["little","big"])
    rate,center,date=W.QLineEdit(),W.QLineEdit(),W.QLineEdit()
    for key,widget in [("Format",fmt),("Ordre",order),("Boutisme",endian),
                       ("Débit en paires/s",rate),("Centre en Hz si connu",center),("UTC si connu",date)]:
        form.addRow(key,widget)
    controls(dlg,form)
    if dlg.exec_():
        args=dict(fmt=fmt.currentText(),order=order.currentText(),endian=endian.currentText(),
                        fs=float(rate.text()),center=float(center.text()) if center.text() else None,
                        utc=date.text() or None)
        return (lambda:read_raw(path,**args)) if defer else read_raw(path,**args)
