"""Accord décimal. Les données lues et les gestes passent par deux chemins distincts."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W

D = Decimal
UNITS = {"": 1, "hz": 1, "khz": 1000, "mhz": 10**6, "ghz": 10**9}


def dec(x):
    return D(str(x))


def frequency(text):
    """Le point est décimal, jamais un séparateur de groupes lors de la saisie."""
    found = re.fullmatch(r"\s*([+−-]?(?:\d{1,3}(?:[ \u202f\u00a0]\d{3})+|\d+)(?:[.,]\d+)?)\s*([kmg]?hz)?\s*", text, re.I)
    if not found:
        raise ValueError("Saisir 200,125 MHz ou 200 125 000 Hz. Un seul séparateur décimal.")
    return D("".join(found[1].split()).replace(",",".").replace("−","-")) * UNITS[(found[2] or "").lower()]


def fmt(value, digits=2, sign=False, groups=True):
    if value is None:
        return "—"
    text = format(dec(value), f"{'+' if sign else ''}{',' if groups else ''}.{digits}f")
    if digits:
        text = text.rstrip("0").rstrip(".")
    return text.replace(",", "\u202f").replace(".", ",").replace("-", "−")


def metric(x, unit="Hz", digits=3, sign=False):
    if x is None:
        return "—"
    for multiple, prefix in ((10**9,"G"), (10**6,"M"), (1000,"k"), (1,"")):
        if abs(x) >= multiple or multiple == 1:
            return f"{fmt(dec(x)/multiple, digits, sign)} {prefix}{unit}"


def validate_range(hz, ranges, *, snap=False):
    """Valider la destination, y compris si le geste saute une plage non couverte."""
    if not ranges:
        raise ValueError("Plage d’accord inconnue")
    nearest=None
    for low, high, step in ranges:
        lo, hi, increment = map(dec,(low,high,step or 0))
        if not lo <= hz <= hi:
            continue
        if not increment or not (hz-lo) % increment:
            return hz
        # La FI relue peut être fractionnaire même si les consignes sont entières.
        # Réaligner uniquement les crans, jamais une saisie hors plage.
        count=((hz-lo)/increment).to_integral_value(rounding=ROUND_HALF_UP)
        candidate=lo+min(count,(hi-lo)//increment)*increment
        if nearest is None or abs(hz-candidate)<abs(hz-nearest[0]):
            nearest=candidate,lo,increment
    if nearest is None:
        raise ValueError("Fréquence hors des plages admises")
    if snap:
        return nearest[0]
    _,lo,increment=nearest
    raise ValueError("Pas attendu à partir de "+metric(lo)+" · "+fmt(increment,6)+" Hz")


class Dial(W.QWidget):
    edited = C.pyqtSignal(object)
    stepChanged = C.pyqtSignal(object)
    refused = C.pyqtSignal(str)
    cancelled = C.pyqtSignal()
    def __init__(self, channel, parent=None):
        super().__init__(parent)
        self.setObjectName("vfo"+channel)
        self.setAccessibleName("Accord "+channel+" en Hz")
        self.setFocusPolicy(C.Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Fixed)
        self.setFixedHeight(39)
        self.setMinimumWidth(163)
        self.channel = channel
        self.accent = "#40dfe9" if channel=="A" else "#70e5b7"
        self.active = 4 if channel=="A" else 0
        self.ranges = [(0,D("999999999999.999999"),0)]
        self.by_step = False
        self.range_message = ""
        self.value = None
        self.signed = False
        self.readonly = ""
        self.precision = 0 if channel=="A" else 2
        self.remainder = 0
        self.editor = W.QLineEdit(self,objectName="entry"+channel)
        self.editor.setPlaceholderText("200,125 MHz ou 200125000 Hz")
        self.editor.setToolTip("Hz, kHz, MHz ou GHz · un seul point ou virgule décimale")
        self.editor.hide()
        self.editor.installEventFilter(self)
        self.single = C.QTimer(self,singleShot=True)
        self.single.timeout.connect(self._click)
        self.editor.returnPressed.connect(self.accept)
        self._pressed = None

    @property
    def step(self):
        return 10**self.active if self.active >= 0 else D(10)**self.active

    def change_digit(self, power):
        power = max(-self.precision,min(11,power))
        if power != self.active:
            self.active, self.remainder = power, 0
            self.stepChanged.emit(self.step)
            self.update()

    def telemetry(self, value, reason="", signed=False):
        hz = dec(value) if value is not None else None
        if hz is not None and (not hz.is_finite() or abs(hz)>=10**12):
            hz, reason = None, "Fréquence hors affichage"
        self.value, self.readonly, self.signed = hz, reason, signed
        if reason:
            self.editor.hide()
            self.single.stop()
        precision = 2 if self.channel=="B" else 0
        if hz is not None and hz != int(hz):
            precision = max(precision, min(6,-hz.normalize().as_tuple().exponent))
        self.precision = precision
        self.change_digit(self.active)
        self.setToolTip((reason+"\n" if reason else "") +
                        ("Inconnue" if hz is None else format(hz,"f").replace(".",",")+" Hz")+
                        "\nMolette ou ↑ ↓ · ← → décade · Entrée pour saisir · Échap pour annuler")
        self.setCursor(C.Qt.ArrowCursor if reason else C.Qt.PointingHandCursor)
        self.update()

    def _items(self):
        v = (abs(self.value) if self.value is not None else D(0)).quantize(D(1).scaleb(-self.precision),rounding=ROUND_HALF_UP)
        s = f"{v:0{12+(1+self.precision if self.precision else 0)}.{self.precision}f}".replace(".","")
        cells = []
        if self.signed or (self.value is not None and self.value<0):
            cells.append(("−" if self.value and self.value<0 else "+",None,.74))
        for i, digit in enumerate(s):
            exponent = 11-i
            if i in (3,6,9,12):
                cells.append(("," if i==12 else ".",None,.47))
            cells.append((digit if self.value is not None else "–",exponent,1. if i<12 else .75))
        unit = min(23., (self.width()-24)/sum(z for _,_,z in cells))
        left = 0.
        for char,power,weight in cells:
            yield char,power,C.QRectF(left,1,unit*weight,self.height()-2),unit
            left += unit*weight

    def paintEvent(self,event):
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.Antialiasing)
        lead = True
        f = G.QFont("Consolas")
        f.setStyleHint(G.QFont.Monospace)
        f.setBold(True)
        for char, power, rect, size in self._items():
            active = self.active==power
            if power is not None and (char!="0" or power<=0):
                lead = False
            if active:
                p.setPen(C.Qt.NoPen)
                p.setBrush(G.QColor("#144155" if self.channel=="A" else "#145041"))
                p.drawRoundedRect(rect.adjusted(0,1,0,-1),3,3)
                p.fillRect(C.QRectF(rect.x(),rect.bottom()-3,rect.width(),2),G.QColor(self.accent))
            color = self.accent if active or power is not None and power<0 else "#7793a9" if lead or power is None else "#f2f7fc"
            p.setPen(G.QColor(color))
            f.setPixelSize(max(10,min(33,int(size*(1.12 if power is not None and power<0 else 1.63)))))
            p.setFont(f)
            p.drawText(rect,C.Qt.AlignCenter,char)
        f.setPixelSize(13)
        p.setFont(f)
        p.setPen(G.QColor("#aec4d5"))
        p.drawText(C.QRectF(rect.right()+3,3,22,self.height()-4),C.Qt.AlignCenter,"Hz")
        if self.hasFocus():
            p.setPen(G.QPen(G.QColor(self.accent),1,C.Qt.DotLine))
            p.setBrush(C.Qt.NoBrush)
            p.drawRoundedRect(self.rect().adjusted(0,0,-1,-1),3,3)
        p.end()

    def _at(self,pos):
        for _,power,r,_ in self._items():
            if power is not None and r.contains(C.QPointF(pos)):
                self.change_digit(power)
                return True
        return False

    def mouseMoveEvent(self,event):
        self._at(event.pos())

    def mousePressEvent(self,event):
        if event.button()==C.Qt.LeftButton and self._at(event.pos()):
            self._pressed = self.step if event.y()<self.height()/2 else -self.step
            self.single.start(W.QApplication.doubleClickInterval())

    def _click(self):
        if self._pressed is not None:
            self.adjust(self._pressed)
        self._pressed = None

    def mouseDoubleClickEvent(self,event):
        self.single.stop()
        self._pressed = None
        self.begin()

    def wheelEvent(self,event):
        if self._at(event.pos()):
            self.remainder += event.angleDelta().y() or event.pixelDelta().y()*8
            steps = int(self.remainder/120)
            self.remainder -= steps*120
            if steps:
                self.adjust(steps*self.step)
            event.accept()
        else:
            event.ignore()

    def keyPressEvent(self,event):
        key=event.key()
        if key in (C.Qt.Key_Left,C.Qt.Key_Right):
            self.change_digit(self.active+(1 if key==C.Qt.Key_Left else -1))
        elif key in (C.Qt.Key_Down,C.Qt.Key_Up):
            self.adjust(self.step if key==C.Qt.Key_Up else -self.step)
        elif key in (C.Qt.Key_Return,C.Qt.Key_Enter):
            self.begin()
        elif key==C.Qt.Key_Escape:
            self.single.stop()
            self.cancelled.emit()
        else:
            super().keyPressEvent(event)

    def adjust(self,delta):
        if self.value is None or self.readonly:
            self.refused.emit(self.readonly or "Fréquence inconnue")
            return
        self.by_step = True
        try:
            self.propose(self.value+dec(delta))
        finally:
            self.by_step = False

    def propose(self,hz):
        try:
            if self.readonly:
                raise ValueError(self.readonly)
            if self.range_message and not any(lo<=hz<=hi for lo,hi,_ in self.ranges):
                raise ValueError(self.range_message)
            validate_range(hz,self.ranges)
            if abs(hz)>=10**12:
                raise ValueError("Douze chiffres maximum")
        except (ValueError,InvalidOperation) as exc:
            self.refused.emit(str(exc))
            return False
        if hz!=self.value:
            self.value=hz
            self.edited.emit(int(hz) if hz==int(hz) else hz)
            self.update()
        return True

    def begin(self):
        if self.readonly:
            self.refused.emit(self.readonly)
            return
        self.editor.setGeometry(self.rect())
        self.editor.setText(("" if self.value is None else format(self.value,"f").replace(".",",")+" Hz"))
        self.editor.show()
        self.editor.setFocus()
        self.editor.selectAll()

    def accept(self):
        try:
            v=frequency(self.editor.text())
            if self.propose(v):
                self.editor.hide()
                self.setFocus()
        except (ValueError,InvalidOperation) as exc:
            self.refused.emit(str(exc))

    def eventFilter(self,obj,event):
        if obj is self.editor:
            if event.type()==C.QEvent.KeyPress and event.key()==C.Qt.Key_Escape:
                self.editor.hide()
                self.setFocus()
                return True
            if event.type()==C.QEvent.FocusOut:
                self.editor.hide()
        return super().eventFilter(obj,event)
