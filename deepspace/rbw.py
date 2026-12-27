"""Independent native RBW controls. Only fftRequested crosses into processing."""
from dataclasses import dataclass, replace
import math
import re

from PyQt5 import QtCore as C, QtWidgets as W

from .dsp import FFT

WINDOWS = {"hann": "Hann", "boxcar": "Rectangulaire", "blackman": "Blackman"}
NMAX = 2_000_000


def number(value, digits=3):
    return f"{value:,.{digits}f}".rstrip("0").rstrip(".").replace(",", " ").replace(".", ",")


def frequency(hz, digits=3):
    if hz >= 1000:
        return number(hz/1000, digits) + " kHz"
    if 0 < hz < 1:
        return number(hz*1000, max(digits, 3-int(math.floor(math.log10(hz*1000))))) + " mHz"
    return number(hz, digits) + " Hz"


def duration(t):
    if t >= 1:
        return number(t) + " s"
    if t >= .001:
        return number(t*1000) + " ms"
    return number(t*1.e6) + " µs"


def parse(value, seconds=False):
    units = ({"s": 1., "ms": .001, "µs": 1.e-6, "us": 1.e-6} if seconds else
             {"hz": 1., "mhz": .001, "khz": 1000.})
    match = re.fullmatch(r"([0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)\s*([a-zA-Zµ]*)", value.strip())
    if not match or match[2].startswith("M") or match[2].lower() not in ("", *units):
        raise ValueError("Durée attendue en µs, ms ou s" if seconds else "RBW attendue en mHz, Hz ou kHz")
    result = float(match[1].replace(",", "."))*units.get(match[2].lower(), 1.)
    if result <= 0 or not math.isfinite(result):
        raise ValueError("Choisir une valeur strictement positive")
    return result


def limits(fs, fft):
    if fs is None or not math.isfinite(fs) or fs <= 0:
        raise ValueError("Débit de la branche inconnu")
    return fs/NMAX, fs/max(2, fft.overlap+1)


def closest(fs, fft, requested):
    lo, hi = limits(fs, fft)
    if not lo <= requested <= hi:
        other = lo if not requested >= lo else hi
        raise ValueError(f"RBW de {frequency(lo, 8)} à {frequency(hi, 8)}. "
                         f"Limite proche {frequency(other, 8)} pour une FFT de {duration(1/other)}.")
    target = fs/requested
    candidates = {max(2, fft.overlap+1, min(NMAX, n)) for n in (math.floor(target), math.ceil(target))}
    return replace(fft, n=min(candidates, key=lambda n: (abs(fs/n-requested), n)))


def steps(fs, fft):
    """1-2-5 presets rounded to unique, attainable values plus both limits."""
    lo, hi = limits(fs, fft)
    targets = [m*10.**p for p in range(math.floor(math.log10(lo)), math.ceil(math.log10(hi))+1)
               for m in (1, 2, 5) if lo <= m*10.**p <= hi]
    presets = {closest(fs, fft, target): target for target in targets}
    for target in (lo, hi):
        presets.setdefault(closest(fs, fft, target), target)
    return sorted(presets.items(), key=lambda pair: -pair[0].n)


@dataclass(frozen=True)
class Resolution:
    hz: float
    grid: float
    enbw: float
    seconds: float
    hop: float


def resolution(fs, fft):
    limits(fs, fft)
    # The periodic windows of FFT consist of harmonics 0..2. For N > 4
    # their first two moments are exact on eight points. This avoids
    # populating FFT.grid's LRU with million-bin arrays just for a tooltip.
    little = min(fft.n, 8)
    _, _, norm, ratio = FFT(little, fft.window).grid(little)
    if norm <= 0 or not math.isfinite(ratio) or ratio <= 0:
        raise ValueError("Normalisation de fenêtre invalide")
    return Resolution(fs/fft.n, fs/(fft.n*fft.pad), ratio*fs/fft.n,
                      fft.n/fs, (fft.n-fft.overlap)/fs)


def describe(fs, fft):
    r = resolution(fs, fft)
    return (f"RBW native Fs/N = 1/T · {frequency(r.hz, 9)}\n"
            + f"{WINDOWS[fft.window]} · N = {fft.n:,} points · K = {fft.n*fft.pad:,} points\n".replace(",", " ")
            + f"T = {duration(r.seconds)} · pas de temps {duration(r.hop)}\n"
            f"Pas de grille Fs/K = {frequency(r.grid, 9)} · ENBW = {frequency(r.enbw, 9)}\n"
            "L’ajout de zéros affine la grille. Le zoom, le filtre et la bande du canal sont indépendants.")


class FFTEditor(W.QDialog):
    """Tune the same integer window via a requested bandwidth, N, or T."""
    def __init__(self, parent, fs, fft):
        super().__init__(parent)
        self.setWindowTitle("Résolution du spectre " + parent.channel)
        self.fs = fs
        self.setMinimumWidth(365)
        outer = W.QVBoxLayout(self)
        self.form = W.QFormLayout()
        outer.addLayout(self.form)

        def field(name, label, widget):
            widget.setObjectName(name+parent.channel)
            self.form.addRow(label, widget)
            return widget

        self.rbw = field("targetRbw", "RBW demandée", W.QLineEdit())
        self.time = field("targetTime", "Durée demandée", W.QLineEdit())
        self.n = field("fftN", "Échantillons N", W.QSpinBox())
        self.n.setRange(2, NMAX)
        self.n.setValue(fft.n)
        self.window = field("fftWindow", "Fenêtre", W.QComboBox())
        for key, name in WINDOWS.items():
            self.window.addItem(name, key)
        self.window.setCurrentIndex(self.window.findData(fft.window))
        self.overlap = field("fftOverlap", "Recouvrement en points", W.QSpinBox())
        self.overlap.setRange(0, NMAX-1)
        self.overlap.setValue(fft.overlap)
        self.pad = field("fftPad", "Taille de grille K / N", W.QSpinBox())
        self.pad.setRange(1, 8)
        self.pad.setValue(fft.pad)
        self.report = W.QLabel()
        self.report.setWordWrap(True)
        self.report.setMinimumHeight(98)
        outer.addWidget(self.report)
        self.buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
        self.buttons.button(W.QDialogButtonBox.Cancel).setText("Annuler")
        self.buttons.button(W.QDialogButtonBox.Ok).setText("Proposer")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        outer.addWidget(self.buttons)
        self.rbw.textEdited.connect(lambda: self.sync("rbw"))
        self.time.textEdited.connect(lambda: self.sync("time"))
        self.n.valueChanged.connect(lambda: self.sync("n"))
        for signal in (self.overlap.valueChanged, self.pad.valueChanged, self.window.currentIndexChanged):
            signal.connect(lambda: self.sync(self.source))
        self.sync("n")

    def sync(self, source):
        self.source = source
        try:
            overlap = self.overlap.value()
            cfg = FFT(max(self.n.value(), overlap+1), self.window.currentData(), self.pad.value(), overlap)
            if source == "rbw":
                cfg = closest(self.fs, cfg, parse(self.rbw.text()))
            elif source == "time":
                n = round(self.fs*parse(self.time.text(), seconds=True))
                if not max(2, overlap+1) <= n <= NMAX:
                    raise ValueError(f"Durée de {duration(max(2, overlap+1)/self.fs)} à {duration(NMAX/self.fs)}")
                cfg = replace(cfg, n=n)
            elif self.n.value() <= overlap:
                raise ValueError("Le recouvrement doit être inférieur à N.")
            if source != "rbw":
                self.rbw.setText(frequency(self.fs/cfg.n, 9))
            if source != "time":
                self.time.setText(number(cfg.n/self.fs, 12) + " s")
            with C.QSignalBlocker(self.n):
                self.n.setValue(cfg.n)
            self.report.setText(describe(self.fs, cfg))
            self.fft = cfg
        except (ValueError, OverflowError) as error:
            self.fft = None
            self.report.setText(str(error))
        self.buttons.button(W.QDialogButtonBox.Ok).setEnabled(self.fft is not None)


class RBWControl(W.QWidget):
    fftRequested = C.pyqtSignal(object)
    preview = C.pyqtSignal(str)
    reviewCancelled = C.pyqtSignal()

    def __init__(self, channel):
        super().__init__()
        self.channel = channel
        self.fs = self.fft = self.proposal = self.editor = self.review = None
        self.timer = C.QTimer(self, singleShot=True, interval=150)
        self.timer.timeout.connect(self.send)
        self.delta = 0
        self.waiting = False
        self.setObjectName("rbw"+channel)
        self.setFocusPolicy(C.Qt.StrongFocus)
        self.setFixedSize(176, 26)
        box = W.QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        for key, name, size, callback in (
                ("finer", "‹", 25, lambda: self.step(-1)),
                ("value", "RBW —", 126, self.quick),
                ("wider", "›", 25, lambda: self.step(1))):
            button = W.QToolButton()
            button.setObjectName("rbw"+key.title()+channel)
            button.setFixedSize(size, 26)
            button.setText(name)
            button.setFocusPolicy(C.Qt.NoFocus)
            button.clicked.connect(callback)
            button.installEventFilter(self)
            box.addWidget(button)
            setattr(self, key, button)
        self.finer.setAccessibleName("Affiner la résolution " + channel)
        self.wider.setAccessibleName("Élargir la résolution " + channel)
        self.setAccessibleName("RBW du spectre " + channel)
        self.show_focus(False)

    def show_focus(self, focus):
        accent, bg, border = (("#47e7ef", "#0c3444", "#1a788a") if self.channel == "A" else
                              ("#7cebbb", "#103b34", "#237461"))
        self.setStyleSheet("""
            QToolButton {background:%s; color:%s; border:1px solid %s; padding:0;
                         font-weight:600; font-size:14px; border-radius:3px;}
            QToolButton:hover {border-color:%s;}
            QToolButton:disabled {color:#96b6c8;}
        """ % (bg, accent, accent if focus else border, accent))

    def focusInEvent(self, event):
        self.show_focus(True)
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.show_focus(False)
        super().focusOutEvent(event)

    def set_fft(self, fs, fft):
        if self.review is not None and (fs, fft) != (self.fs, self.fft):
            self.reviewCancelled.emit()
        if self.editor is not None and (fs, fft) != (self.fs, self.fft):
            self.editor.reject()
        self.fs, self.fft = fs, fft
        self.waiting = False
        self.cancel()

    def cancel(self):
        self.timer.stop()
        self.proposal = None
        self.refresh()

    def set_review(self, fft):
        # Show the applied RBW while the operator reviews the next grid.
        # Further wheel steps still start from the requested value.
        self.review = fft
        self.waiting = False
        self.cancel()

    def refresh(self):
        # B may require confirmation. Keep its active value next to the proposal.
        fs = self.fs
        fft = self.fft if self.channel == "B" else (self.proposal or self.fft)
        if fs is None or fft is None:
            self.value.setText("RBW —")
            self.setToolTip("Débit inconnu")
            self.setDisabled(True)
            return
        self.setEnabled(True)
        r = resolution(fs, fft)
        value = "RBW " + frequency(r.hz)
        self.value.setText(value)
        self.value.setStyleSheet("font-size:12px" if len(value) > 14 else "")
        self.value.setToolTip(describe(fs, fft) + "\nMolette ou flèches. Cliquer pour régler par valeur.")
        self.value.setAccessibleName(value)
        for direction, button, msg in ((-1, self.finer, "Plus fin, FFT plus longue"),
                                       (1, self.wider, "Plus large, FFT plus courte")):
            target = self.adjacent(direction)
            button.setEnabled(target is not None)
            button.setToolTip(msg + ("\n" + frequency(fs/target[0].n, 6) + " · "
                                      + duration(target[0].n/fs) if target else "\nLimite atteinte"))

    def adjacent(self, direction):
        cfg = self.proposal or self.review or self.fft
        choices = steps(self.fs, cfg)
        return next(((fft, requested) for fft, requested in (choices if direction > 0 else reversed(choices))
                     if (cfg.n-fft.n)*direction > 0), None)

    def step(self, direction):
        if self.isEnabled() and (target := self.adjacent(direction)):
            self.propose(*target)

    def propose(self, fft, requested=None):
        self.setFocus(C.Qt.OtherFocusReason)
        if self.review is not None:
            self.reviewCancelled.emit()
        if fft == self.fft:
            self.cancel()
            self.preview.emit("")
            return
        self.proposal = fft
        self.refresh()
        target = self.fs/fft.n
        text = "→ " + frequency(target, 6)
        if requested and not math.isclose(requested, target):
            text = frequency(requested, 6) + " " + text
        self.preview.emit(text + " · FFT " + duration(fft.n/self.fs))
        self.timer.start()

    def send(self):
        if self.proposal is not None:
            self.waiting = True
            self.fftRequested.emit(self.proposal)

    def event(self, event):
        # A pending burst belongs to this control. Let the window handle
        # Escape only once it owns a confirmation request.
        if (event.type() == C.QEvent.ShortcutOverride and event.key() == C.Qt.Key_Escape
                and self.timer.isActive()):
            event.accept()
            return True
        return super().event(event)

    def eventFilter(self, watched, event):
        if event.type() == C.QEvent.Wheel and self.isEnabled():
            self.wheelEvent(event)
            return True
        return super().eventFilter(watched, event)

    def wheelEvent(self, event):
        self.delta += event.angleDelta().y() or event.pixelDelta().y()*3
        while abs(self.delta) >= 120:
            direction = 1 if self.delta > 0 else -1
            self.delta -= 120*direction
            self.step(direction)
        event.accept()

    def keyPressEvent(self, event):
        key = event.key()
        if key in (C.Qt.Key_Left, C.Qt.Key_Down):
            self.step(-1)
        elif key in (C.Qt.Key_Right, C.Qt.Key_Up):
            self.step(1)
        elif key in (C.Qt.Key_Enter, C.Qt.Key_Return, C.Qt.Key_Space):
            self.quick()
        elif key == C.Qt.Key_Escape:
            self.cancel()
            self.preview.emit("")
        else:
            super().keyPressEvent(event)

    def quick(self):
        if not self.isEnabled():
            return
        menu = W.QMenu(self)
        menu.setAttribute(C.Qt.WA_DeleteOnClose)
        selected = self.proposal or self.review or self.fft
        for fft, request in steps(self.fs, selected):
            text = frequency(request, 6)
            if not math.isclose(request, self.fs/fft.n):
                text += "   →   " + frequency(self.fs/fft.n, 6)
            action = menu.addAction(text)
            action.setEnabled(fft != selected)
            action.triggered.connect(lambda _, f=fft, r=request: self.propose(f, r))
        menu.addSeparator()
        menu.addAction("Autre valeur…", self.edit)
        menu.popup(self.mapToGlobal(C.QPoint(0, self.height())))

    def edit(self):
        if not self.isEnabled():
            return
        if self.editor is not None:
            self.editor.raise_()
            return
        dlg = self.editor = FFTEditor(self, self.fs, self.proposal or self.review or self.fft)
        dlg.setAttribute(C.Qt.WA_DeleteOnClose)
        dlg.accepted.connect(lambda: self.propose(dlg.fft) if dlg.fft else None)
        dlg.finished.connect(lambda: setattr(self, "editor", None))
        dlg.show()
