"""Profil convertisseur indépendant du matériel, et transformations des deux VFO."""
from dataclasses import replace
from decimal import Decimal
from math import prod
from PyQt5 import QtCore as C, QtWidgets as W
from .model import RF
from .dial import frequency, dec, fmt


def exact(rf):
    return RF(None if rf.center is None else dec(rf.center),
              tuple((dec(lo), sign) for lo,sign in rf.chain),rf.sigma,dec(rf.upstream))


def sky(rf,q=0):
    return exact(rf).sky(dec(0),dec(q))


def physical(rf,requested):
    r=exact(rf)
    return r.center+r.sigma*r.a(dec(requested))


def intermediate(rf,q):
    if rf.center is not None:
        return dec(rf.center)+rf.sigma*(dec(q)+dec(rf.upstream))


def station_rf(center,profile):
    chain=[]
    if profile.get("enabled"):
        for stage in profile["stages"]:
            lo=dec(stage["nominal"])+dec(stage["correction"])
            if not 0<lo<10**12:
                raise ValueError("OL corrigé hors plage")
            chain.append((float(lo),stage["sign"]))
    return RF(center,tuple(chain),profile.get("sigma",1),float(profile.get("upstream",0)))


def legacy(data):
    stages=[dict(nominal=str(x),correction="0",sign=sign,error=None,reference="")
            for x,sign in data.get("chain",[(x["lo_hz"],x["sign"]) for x in data.get("lo_chain",[])])]
    return dict(name="Chaîne archivée" if stages else "Direct",enabled=bool(stages),stages=stages,
                sigma=data.get("sigma",data.get("spectrum_sign",1)),
                upstream=str(data.get("upstream",data.get("upstream_translation_hz",0))))


def uncertainty(profile):
    errors=[s["error"] for s in profile.get("stages",())] if profile.get("enabled") else []
    return None if not errors or None in errors else sum(map(float,errors))


def rebase(law,old,new):
    """Conserver toute la trajectoire ciel lors d'un changement réel de FI."""
    if old is None or new is None or old==new or law.source=="Antrack/continuous":
        return law
    delta = new.sigma*(dec(old.center)-dec(new.center))
    if law.table:
        return replace(law,table=tuple((t,float(dec(q)+delta)) for t,q in law.table))
    return replace(law,q=float(dec(law.q)+delta))


def displaced(law,delta):
    if law.table or law.slope or law.source.startswith("Antrack"):
        return replace(law,bias=float(dec(law.bias)+dec(delta)))
    return replace(law,q=float(dec(law.q)+dec(delta)))


def retuned_law(frame,cfg,old,new,auto_center):
    """Conserver la RF si possible, sinon centrer B au premier IQ du nouvel accord."""
    from .aim import tuning
    law=rebase(cfg.law,old,new)
    if (not auto_center or old.center==new.center or law.source=="Antrack/continuous"
            or not law.valid(frame.t0)):
        return law,False
    check=tuning(frame,new,cfg,law=law)
    if check["margin_hz"]>=0:
        return law,False
    # Ne pas perdre la pente ou la table d'une prédiction. Le biais porte
    # uniquement sur B et son origine est la date de la transition effective.
    if law.table or law.slope or law.source.startswith("Antrack"):
        return displaced(law,-check["q_hz"]),True
    return replace(law,q=0.,bias=0.),True


class ChainEditor(W.QWidget):
    submitted=C.pyqtSignal(object)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setObjectName("chainEditor")
        self.center=self.q=None
        box=W.QVBoxLayout(self)
        form=W.QFormLayout()
        box.addLayout(form)
        self.on=W.QCheckBox("Conversion active",objectName="chainEnabled")
        self.name=W.QLineEdit(objectName="stationName")
        self.preset=W.QPushButton("Bande X · PLL 7,1 GHz",objectName="stationX")
        self.preset.clicked.connect(self.band_x)
        form.addRow(self.on,self.preset)
        form.addRow("Profil",self.name)
        self.grid=W.QTableWidget(0,5,objectName="stages")
        self.grid.setHorizontalHeaderLabels(["OL nominal","Correction (Hz)","Injection","Erreur ± Hz","Étalonnage"])
        self.grid.setToolTip("Ordre du ciel au SDR. Correction = OL réel moins OL nominal. Laisser l’erreur vide si inconnue.")
        for col,width in enumerate((139,110,138,88,133)):
            self.grid.setColumnWidth(col,width)
        self.grid.setMinimumHeight(92)
        self.grid.setMaximumHeight(127)
        box.addWidget(self.grid)
        commands=W.QHBoxLayout()
        box.addLayout(commands)
        for label,slot in [("+ Étage",lambda:self.add({})),("Supprimer",self.remove),
                           ("Monter",lambda:self.move(-1)),("Descendre",lambda:self.move(1))]:
            b=W.QPushButton(label)
            b.clicked.connect(slot)
            commands.addWidget(b)
        spec=W.QFormLayout()
        box.addLayout(spec)
        self.swap=W.QCheckBox("Spectre I/Q inversé")
        self.up=W.QLineEdit("0",objectName="upstreamHz")
        self.test=W.QLineEdit(objectName="previewRF")
        self.test.setPlaceholderText("Facultatif · ex. 8 400 125 000 Hz")
        spec.addRow("Entrée",self.swap)
        spec.addRow("Translation déjà soustraite",self.up)
        spec.addRow("RF visée pour l’aperçu",self.test)
        self.info=W.QLabel(objectName="conversionPreview")
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(C.Qt.TextSelectableByMouse)
        self.info.setStyleSheet("background:#10273b;color:#80ebdd;padding:10px;border-radius:4px")
        box.addWidget(self.info)
        footer=W.QLabel("La FI ne change pas. Aucun ordre à la PLL. Désactivez la conversion si la source fournit déjà la RF ciel.")
        footer.setWordWrap(True)
        box.addWidget(footer)
        # Only edits trigger a submission. Telemetry and profile loads also
        # refresh the preview, but must never reconfigure the pipeline.
        self._loading=False
        self.debounce=C.QTimer(self,interval=180,singleShot=True)
        self.debounce.timeout.connect(self.submit)
        self.test.textChanged.connect(self.preview)
        self.up.textEdited.connect(self.edited)
        self.name.editingFinished.connect(self.edited)
        self.swap.toggled.connect(self.edited)
        self.on.toggled.connect(self.edited)
        self.grid.itemChanged.connect(self.edited)
        self.load(legacy({}))

    def band_x(self):
        self.load(dict(name="Bande X · PLL 7,1 GHz",enabled=True,
                  stages=[dict(nominal="7,1 GHz",sign=1,correction="0",reference="",error=None)]))
        self.edited()

    def add(self,stage):
        with C.QSignalBlocker(self.grid):
            n=self.grid.rowCount()
            self.grid.insertRow(n)
            for i,key in enumerate(("nominal","correction","sign","error","reference")):
                if i==2:
                    sign=W.QComboBox()
                    sign.addItems(["Basse · OL + FI","Haute · OL − FI"])
                    sign.setCurrentIndex(0 if stage.get("sign",1)==1 else 1)
                    self.grid.setCellWidget(n,i,sign)
                    sign.currentIndexChanged.connect(self.edited)
                else:
                    value=stage.get(key)
                    self.grid.setItem(n,i,W.QTableWidgetItem(str(value if value is not None else "0" if i==1 else "")))
        self.edited()

    def move(self,direction):
        i=self.grid.currentRow()
        j=i+direction
        if i<0 or not 0<=j<self.grid.rowCount():
            return
        try:
            d=self.values()
        except ValueError as exc:
            self.info.setText(str(exc))
            return
        s=d["stages"]
        s[i],s[j]=s[j],s[i]
        self.load(d)
        self.grid.selectRow(j)
        self.edited()

    def remove(self):
        if self.grid.currentRow()>=0:
            self.grid.removeRow(self.grid.currentRow())
            self.edited()

    def load(self,profile):
        self.debounce.stop()
        self._loading=True
        try:
            self.grid.setRowCount(0)
            self.name.setText(profile.get("name","Direct"))
            self.on.setChecked(bool(profile.get("enabled")))
            self.swap.setChecked(profile.get("sigma",1)==-1)
            self.up.setText(str(profile.get("upstream",0)))
            self.test.clear()
            for stage in profile.get("stages",()):
                self.add(stage)
        finally:
            self._loading=False
        self.preview()

    def values(self):
        stages=[]
        for i in range(self.grid.rowCount()):
            get=lambda j:self.grid.item(i,j).text().strip()
            error=frequency(get(3)) if get(3) else None
            if error is not None and error<0:
                raise ValueError("Incertitude positive requise")
            stages.append(dict(nominal=str(frequency(get(0))),correction=str(frequency(get(1) or "0")),
                          error=None if error is None else str(error),reference=get(4),
                          sign=1 if self.grid.cellWidget(i,2).currentIndex()==0 else -1))
        if self.on.isChecked() and not stages:
            raise ValueError("Ajoutez un étage ou choisissez le profil Bande X.")
        return dict(stages=stages,enabled=self.on.isChecked(),sigma=-1 if self.swap.isChecked() else 1,
                    upstream=str(frequency(self.up.text() or "0")),name=self.name.text().strip() or "Station")

    def refresh(self,center,q):
        self.center,self.q=center,q
        self.preview()

    def preview(self,*_):
        try:
            d=self.values()
            rf=station_rf(self.center,d)
            sign=rf.sigma*prod(s for _,s in rf.chain)
            txt=("Spectre direct" if sign>0 else "Spectre inversé")+"   ·   "
            e=uncertainty(d)
            txt+= "Calibration inconnue" if e is None else f"± {fmt(e,6)} Hz"
            if self.center is None:
                txt+="\nCentre inconnu"
            else:
                txt+=f"\nRF A   {fmt(sky(rf),6)} Hz    /    FI SDR   {fmt(rf.center,6)} Hz"
                if self.q is not None:
                    txt+=f"\nRF B   {fmt(sky(rf,self.q),6)} Hz    /    FI B   {fmt(intermediate(rf,self.q),6)} Hz"
                if self.test.text().strip():
                    txt+="\nFI à demander   "+fmt(physical(rf,frequency(self.test.text())),6)+" Hz"
            self.info.setText(txt)
        except (ValueError,ArithmeticError) as error:
            self.info.setText(str(error))

    def edited(self,*_):
        if not self._loading:
            self.preview()
            self.debounce.start()

    def submit(self):
        try:
            profile=self.values()
            station_rf(self.center,profile)
        except (ValueError,ArithmeticError) as error:
            self.info.setText(str(error))
            return
        self.submitted.emit(profile)
