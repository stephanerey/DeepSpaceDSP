"""Linked spectrum / waterfall displays. The GUI consumes interval PSDs only.

All streaming state below is private to the renderer. It can be discarded,
rescaled, or frozen without any effect on a scientific accumulator.
"""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass, replace
import math

import numpy as np
import pyqtgraph as pg
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W

from .appearance import Appearance, DisplayEditor, TRACES, app_icon
from .axes import AxisContext
from .clocks import ClockControl, details, moment, offset, time_label
from .dsp import Spectrum
from .rbw import RBWControl, WINDOWS, duration, frequency, number, resolution
from .model import Law, RF

__all__ = ["Scope", "app_icon"]


def _db(p):
    return 10 * np.log10(np.maximum(p, 1.e-30))


def _for_display(x, limit):
    """Preserve narrow peaks when more bins are available than screen columns."""
    if len(x) <= limit:
        return np.array(x, dtype=np.float64, copy=True)
    offsets = np.arange(limit, dtype=np.int64) * len(x) // limit
    return np.maximum.reduceat(x, offsets).astype(np.float64)


@dataclass(frozen=True)
class Line:
    start: int
    stop: int
    radius: int
    segment: str
    t0: float
    t1: float
    q: float
    count: int
    values: np.ndarray
    expected: float | None = None
    context: AxisContext | None = None
    rf: RF | None = None
    law: Law | None = None
    break_before: str | None = None
    # Mean and minimum full-band power of the represented FFTs, before
    # bin reduction, image projection and the optional maximum per bin.
    power_fs: float | None = None
    minimum_fs: float | None = None

    def utc(self, seconds):
        return self.context.utc(seconds) if self.context else None

    def stamp(self, seconds):
        date = self.utc(seconds)
        if date is None:
            return f"{seconds:.6f} s"
        return date.strftime("%Y-%m-%d %H:%M:%S.%f UTC")

    @property
    def mid(self):
        return (self.t0 + self.t1) * .5


class History:
    """Bounded, timestamped display intervals. None denotes a discontinuity."""
    WATERFALL_BYTES = 32 << 20

    def __init__(self, profile):
        self.rows = deque(maxlen=profile.history)
        self.trace_count = 0
        self.last = None
        self.reference = None
        self.echoes = deque(maxlen=5)

    def push(self, row, profile, expected, rf, law, boundary, *, native=False):
        if boundary:
            self.rows.append(None)
            self.clear_trace()
        self._trace(row, profile)
        self.last = row
        power = float(row.psd.sum(dtype=np.float64))*abs(float(row.hz[1]-row.hz[0]))
        if not math.isfinite(power) or power < 0:
            power = None
        # A is the broadband overview. In B, keep the native bins for zoom
        # and panning, up to the largest unpadded FFT. Only the display copy
        # is float32, never the scientific accumulator or the source PSD.
        if native or len(row.psd) <= 2048:
            values = _for_display(row.psd, 2048)
        elif len(row.psd) <= 2_000_000:
            values = np.array(row.psd, dtype=np.float32, copy=True)
        else:
            values = _for_display(row.psd, 2_000_000).astype(np.float32)
        interval = Line(row.start, row.stop, row.radius, row.segment, row.t0, row.t1,
                        0. if native else row.q, 1, values, expected,
                        row.context, rf, law, boundary, power, power)
        previous = self.rows[-1] if self.rows else None
        if (previous and (previous.count < profile.line_ffts if profile.line_ffts else
                          profile.seconds and row.t1 <= previous.t0 + profile.seconds + 1.e-9)
                and (previous.law == law if native else law is None or law.valid(previous.t0))):
            n = previous.count + 1
            if profile.aggregation == "Maximum":
                p = np.maximum(previous.values, interval.values)
            else:
                p = previous.values + (interval.values - previous.values) / n
            mid = (previous.t0 + interval.t1) * .5
            q = (float(law.evaluate(mid)[0]) if not native and law is not None and law.valid(mid)
                 else previous.q + (interval.q - previous.q) / n)
            if native and law is not None and law.valid(mid) and expected is not None:
                expected = float(law.evaluate(mid)[0])
            average = minimum = None
            if previous.power_fs is not None and power is not None:
                average = previous.power_fs + (power-previous.power_fs)/n
                minimum = min(previous.minimum_fs, power)
            self.rows[-1] = replace(interval, t0=previous.t0, start=previous.start, expected=expected,
                                    count=n, values=p, q=q, break_before=previous.break_before,
                                    power_fs=average, minimum_fs=minimum)
        else:
            self.rows.append(interval)
            # A change in the frequency grid starts a fresh History. Charging
            # gaps as full rows bounds memory without scanning the history.
            while len(self.rows) * values.nbytes > self.WATERFALL_BYTES:
                self.rows.popleft()

    def clear_trace(self):
        self.trace_count = 0
        self.echoes.clear()
        self.reference = None

    def _trace(self, row, profile):
        p = _for_display(row.psd, 16384)
        if not self.trace_count:
            self.mean = p.copy()
            self.low = self.high = self.decay = p
        else:
            self.mean += (p - self.mean) / (self.trace_count + 1)
            self.low, self.high = np.minimum(self.low, p), np.maximum(self.high, p)
            dt = max(0., row.t1 - self.last.t1)
            self.decay = np.maximum(p, self.decay * 10 ** (-profile.decay * dt / 10.))
        self.now = p
        self.echoes.append(p)
        self.trace_count += 1

    def trace(self, mode):
        reference = self.reference
        if mode in ("Référence", "Écart (dB)") and reference is None:
            return None
        if mode == "Écart (dB)":
            return _db(self.now) - _db(reference)
        values = {"Moyenne": self.mean, "Moyenne visuelle": self.mean, "Minimum": self.low, "Maximum": self.high,
                  "Décroissance": self.decay, "Référence": reference}
        return _db(values.get(mode, self.now))


def _power_text(power):
    if power is None:
        return "inconnue"
    if not power:
        return "nulle"
    return number(10*math.log10(power), 2) + " dBFS"


def _line_levels(rows, i):
    """Descriptive readout only. Never compare across a discontinuity."""
    line = rows[i]
    value = _power_text(line.power_fs)
    caption = "FFT présente · " + value if line.count == 1 else "Moyenne · " + value
    detail = "Puissance sur toute la bande · " + value
    if line.count > 1:
        detail += f" en moyenne sur {line.count} FFT · minimum " + _power_text(line.minimum_fs)
    neighbors = []
    for direction in (-1, 1):
        for distance in range(1, 6):
            index = i + direction*distance
            if not 0 <= index < len(rows) or rows[index] is None:
                break
            power = rows[index].power_fs
            if power is not None:
                neighbors.append(power)
    if line.power_fs and len(neighbors) >= 3:
        reference = float(np.median(neighbors))
        if reference > 0.:
            delta = 10*(math.log10(line.power_fs)-math.log10(reference))
            change = ("+" if delta > 0 else "") + number(delta, 2)+" dB"
            caption += " · Δ " + change
            detail += f"\nÉcart à la médiane de {len(neighbors)} lignes voisines · {change}"
    return caption, detail


class LevelAxis(pg.AxisItem):
    """Fixed tenths of a dB for the whole trace, including integer grid lines."""

    def tickStrings(self, values, scale, spacing):
        if spacing * scale < .1 - 1.e-9:
            return []
        return [f"{v*scale:.1f}".replace(".", ",").replace("-0,0", "0,0") for v in values]


class FrequencyAxis(pg.AxisItem):
    """Local coordinates preserve zoom precision even at several GHz."""

    rf = None
    q = 0.

    def configure(self, channel, rf, q):
        if self.rf == rf and self.q == q:
            return
        if bool(self.rf) != bool(rf):
            self.enableAutoSIPrefix(rf is None)
            native = "Fréquence IQ" if channel == "A" else "Résidu"
            self.setLabel("RF ciel · MHz" if rf else native, units="" if rf else "Hz", unitPrefix="")
        self.showLabel(False)
        self.rf, self.q = rf, q
        self.picture = None
        self.update()

    def native_unit(self):
        span = abs(self.range[1]-self.range[0])
        return (1.e-3, "kHz") if span >= 10_000 else (1000., "mHz") if 0 < span < 1 else (1., "Hz")

    def tickStrings(self, values, scale, spacing):
        if not self.rf:
            scale, _ = self.native_unit()
            digits = max(0, min(9, math.ceil(-math.log10(max(1.e-9, spacing*scale)))))
            return [("+" if v > 0 else "") + f"{v*scale:.{digits}f}".replace(".", ",") for v in values]
        digits = max(1, min(12, 6 - math.floor(math.log10(max(1.e-6, spacing)))))
        # Custom unit formatting is reserved for the painted axis. The
        # public tickStrings result remains numeric for coordinate readback.
        digits = max(6, digits) if abs(spacing) < 1 else digits
        return [f"{self.rf.sky(v, self.q)/1.e6:.{digits}f}" for v in values]

    def drawPicture(self, painter, axisSpec, tickSpecs, textSpecs):
        if self.rf:
            textSpecs = [(*args, label.replace(".", ",")) for *args, label in textSpecs]
        super().drawPicture(painter, axisSpec, tickSpecs, textSpecs)

    def tickSpacing(self, minVal, maxVal, size):
        if maxVal == minVal:
            return super().tickSpacing(minVal, maxVal, size)
        # Leave space for the full receiver frequency even in a narrow dock.
        span = abs(maxVal-minVal)
        label_width = (110 if span < 10 else 78) if self.rf else 66
        width = span / max(1, int(size / label_width))
        scale = 10 ** math.floor(math.log10(width))
        step = next(x * scale for x in (1, 2, 5, 10) if x * scale >= width)
        return [(step, 0.)]


class SelectionBox(pg.ViewBox):
    """Left drag selects in the waterfall. Retain the normal wheel zoom."""
    selection = C.pyqtSignal(object, object, bool)

    def mouseClickEvent(self, ev):
        if ev.button() == C.Qt.LeftButton:
            # Scope._click dispatches both plots once via sigMouseClicked.
            ev.accept()
        else:
            super().mouseClickEvent(ev)

    def mouseDragEvent(self, ev, axis=None):
        if ev.button() == C.Qt.LeftButton and axis is None:
            ev.accept()
            self.selection.emit(self.mapToView(ev.buttonDownPos()),
                                self.mapToView(ev.pos()), ev.isFinish())
        else:
            super().mouseDragEvent(ev, axis)


class Scope(W.QWidget):
    """One dockable A or B display. Public methods run on the Qt main thread."""
    selected = C.pyqtSignal(float, float, float, float)
    tuneRequested = C.pyqtSignal(float, object)
    bandChanged = C.pyqtSignal(float, float)
    adjustChanged = C.pyqtSignal(bool)
    fftRequested = C.pyqtSignal(object)
    clockChanged = C.pyqtSignal(str)
    cumulativeChanged = C.pyqtSignal(bool)

    def __init__(self, channel, parent=None):
        super().__init__(parent)
        if channel not in ("A", "B"):
            raise ValueError("Vue A ou B attendue")
        self.channel = channel
        self.setObjectName("scope" + channel)
        self.profile = Appearance(rf_axis=True) if channel == "A" else Appearance(color="#74e5b9", seconds=60.)
        self.zone = C.QTimeZone.systemTimeZone()
        self._live = self.adjust = self._show_cumulative = False
        self._cursor = None
        self._cramped = False
        self._band_limits = self._remaining = self._editor = None
        self._pending_grid = False
        self._fft = self.displayed_fft = (None, None)
        self.displayed_cumulative = None
        self.displayed_product = "last"
        self._digits, self._dst = 2, False
        self.frozen = False
        self.prediction = None
        self.uncertainty = 0.
        self._drag = False
        # Le poste groupe déjà les spectres par tranches de 100 ms. Laisser
        # une seule passe Qt au lot, sans repousser le dessin au lot suivant.
        self._timer = C.QTimer(self, singleShot=True, interval=8)
        self._timer.timeout.connect(self.flush)
        self._layout()
        self._graphics()
        self._apply()
        self.reset()
        self._resolution()

    def paintEvent(self, event):
        painter = G.QPainter(self)
        painter.fillRect(event.rect(), G.QColor("#102236"))
        painter.end()
        super().paintEvent(event)

    def _layout(self):
        channel = self.channel
        color, background, border = (("#47e7ef", "#0c3444", "#1a788a") if channel == "A"
                                     else ("#7cebbb", "#103b34", "#237461"))
        toolbar = W.QHBoxLayout()
        toolbar.setSpacing(6)
        outer = W.QVBoxLayout(self)
        outer.setContentsMargins(6, 3, 6, 3)
        outer.setSpacing(4)
        outer.addLayout(toolbar)

        def label(name, parent=None):
            field = W.QLabel(parent)
            field.setObjectName(name+channel)
            field.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Fixed)
            field.setStyleSheet("color:#bad0e0; font-size:12px; padding:0; background:transparent")
            return field

        def tool(name, text, tip, width, callback=None, check=False):
            button = W.QToolButton()
            button.setObjectName(name+channel)
            button.setText(text)
            button.setToolTip(tip)
            button.setAccessibleName(text + " · vue " + channel)
            button.setCheckable(check)
            button.setFixedSize(width, 25)
            button.setStyleSheet("""
                QToolButton {background:#162e42; color:#e4f2fc; border:1px solid #2b475d;
                             font-size:12px; border-radius:4px; padding:1px 3px;}
                QToolButton:hover, QToolButton:focus {border-color:#39d5e4;}
                QToolButton:checked {background:#ffcc78; color:#071522;}
                QToolButton:disabled {color:#8facc2;}
                QToolButton::menu-indicator {image:none;}
            """)
            if callback:
                button.clicked.connect(callback)
            return button

        self.mode = W.QComboBox()
        self.mode.setObjectName("trace"+channel)
        self.mode.setAccessibleName("Spectre · trace de " + channel)
        self.mode.setFixedSize(143, 25)
        self.mode.setStyleSheet("""
            QComboBox {background:%s; color:%s; font-size:12px; font-weight:500;
                       border:1px solid %s; padding:0 6px; border-radius:4px;}
            QComboBox:hover, QComboBox:focus {border-color:%s;}
        """ % (background, color, border, color))
        self.mode.addItems(TRACES)
        if channel == "B":
            self.mode.insertItem(0, "Cumul B")
        self.mode.setToolTip("Spectre · la moyenne visuelle porte sur les FFT reçues par la vue")
        self.mode.currentTextChanged.connect(self._trace_choice)
        toolbar.addWidget(self.mode)
        self.summary = label("traceInfo")
        toolbar.addWidget(self.summary, 1)
        self.lock = tool("freeze", "Figer", "Geler les deux graphiques de cette vue", 52, self.freeze, True)
        self.home = tool("fit", "Cadrer", "Recentrer la vue sur la largeur reçue sans accorder", 59, self.fit)
        self.options = tool("view", "Vue   ▾", "Apparence, repères et références", 68)
        for button in (self.lock, self.home, self.options):
            toolbar.addWidget(button)
        menu = W.QMenu(self.options)
        menu.addAction("Affichage…", self.edit)
        self.rf_action = menu.addAction("Axe RF au ciel")
        self.rf_action.setCheckable(True)
        self.rf_action.triggered.connect(lambda enabled: self.restore({"rf_axis": enabled}))
        menu.addSeparator()
        self.ref = menu.addAction("Épingler la dernière FFT", self.pin)
        self.zero = menu.addAction("Effacer la trace", self.clear_trace)
        self.zero.setObjectName("clearTrace"+channel)
        self.options.setMenu(menu)
        self.options.setPopupMode(W.QToolButton.InstantPopup)

        row = W.QHBoxLayout()
        outer.addLayout(row)
        row.setSpacing(10)
        self.rbw = RBWControl(channel)
        self.rbw.fftRequested.connect(self.fftRequested)
        self.rbw.preview.connect(self._preview)
        self.fft_label = label("resolution")
        self.fft_apply = W.QPushButton(objectName="applyFft"+channel)
        self.fft_apply.setFixedHeight(25)
        self.fft_apply.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Fixed)
        self.fft_apply.setStyleSheet("QPushButton {background:#483119; color:#ffda93; border:1px solid #bd8a42;"
                                    "border-radius:4px; padding:0; font-size:12px; font-weight:600;}"
                                    "QPushButton:hover, QPushButton:focus {border-color:#ffda93;}")
        self.fft_apply.hide()
        self.fft_button = tool("fft", "FFT…", "Fenêtre, recouvrement, points et durée", 48, self.rbw.edit)
        self.fft_button.setStyleSheet("QToolButton {color:"+color+"; border:none; padding:1px;"
                                      "background:transparent;} QToolButton:focus {border:1px solid "+color+";}")
        row.addWidget(self.rbw)
        row.addWidget(self.fft_label, 1)
        row.addWidget(self.fft_apply, 1)
        row.addWidget(self.fft_button)

        self.canvas = pg.GraphicsLayoutWidget()
        self.canvas.setObjectName("plots"+channel)
        self.canvas.setBackground("#102236")
        self.canvas.ci.layout.setContentsMargins(0, 4, 4, 0)
        self.canvas.ci.layout.setVerticalSpacing(34)
        self.canvas.setMinimumSize(250, 90)
        outer.addWidget(self.canvas, 1)
        self.status = label("readout")
        self.status.setAlignment(C.Qt.AlignCenter)
        self.status.setFixedHeight(17)
        outer.addWidget(self.status)

        self.bar = W.QWidget(self.canvas)
        self.bar.setFixedHeight(26)
        bar = W.QHBoxLayout(self.bar)
        bar.setSpacing(7)
        bar.setContentsMargins(0, 0, 0, 0)
        self.clock = ClockControl(channel)
        self.clock.visibilityChanged.connect(lambda on: self.restore({"clock_visible": on}))
        self.clock.modeChanged.connect(self._change_clock)
        self.clock_label = label("clockInfo")
        self.cadence = label("waterfallInfo")
        self.cadence.setAlignment(C.Qt.AlignRight | C.Qt.AlignVCenter)
        self.speed = tool("speed", "Vitesse   ▾", "Durée par ligne et historique", 83)
        speed = W.QMenu(self.speed)
        for t in (0., .01, .05, .1, .2, .5, 1., 2., 5., 10., 30., 60.):
            action = speed.addAction(duration(t) + " par ligne" if t else "Une FFT par ligne")
            action.triggered.connect(lambda _, value=t: self.restore({"seconds": value}))
        count = speed.addMenu("Nombre de FFT par ligne")
        for n in (1, 2, 5, 10, 15, 20, 50, 100):
            action = count.addAction(f"{n} FFT")
            action.triggered.connect(lambda _, value=n: self.restore({"line_ffts": value}))
        speed.addSeparator()
        speed.addAction("Autres réglages du waterfall…", lambda: self.edit(waterfall=True))
        self.speed.setMenu(speed)
        self.speed.setPopupMode(W.QToolButton.InstantPopup)
        bar.addWidget(self.clock)
        bar.addWidget(self.clock_label, 1)
        bar.addWidget(self.cadence, 2)
        bar.addWidget(self.speed)

    def _position_bar(self):
        self.bar.setGeometry(0, round(self.waterfall.geometry().top())-30, self.canvas.viewport().width(), 26)
        self.bar.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "waterfall"):
            # Replay and protected-change bars can coexist on a 512 px
            # desktop. Collapse the redundant footer before clipping a plot.
            cramped = self.height() < 225
            if cramped != self._cramped:
                self._cramped = cramped
                self.status.setVisible(not cramped)
                self.layout().setContentsMargins(6, 1 if cramped else 3, 6, 1 if cramped else 3)
                self.layout().setSpacing(1 if cramped else 4)
                self.spectrum.getAxis("left").showLabel(not cramped)
                self._tag()
            self._position_bar()
            self._resolution()
            self._summary()
            if self.shown:
                self._clock_labels(self.shown)

    def _graphics(self):
        self.box = SelectionBox(enableMenu=False)
        self.spectrum = self.canvas.addPlot(row=0, col=0, enableMenu=False,
                                           axisItems={"left": LevelAxis(orientation="left")})
        self.frequency_axis = FrequencyAxis(orientation="bottom")
        self.waterfall = self.canvas.addPlot(row=1, col=0, viewBox=self.box, enableMenu=False,
                                            axisItems={"bottom": self.frequency_axis})
        self.box.sigResized.connect(self._position_bar)
        self.waterfall.geometryChanged.connect(self._position_bar)
        self.canvas.ci.layout.setRowStretchFactor(0, 10)
        self.canvas.ci.layout.setRowStretchFactor(1, 11)
        font = G.QFont("Segoe UI")
        font.setPixelSize(11)
        # Size the common gutter once, independently of signal level, clock,
        # elapsed time and the number of rows currently in the waterfall.
        metrics = G.QFontMetrics(font)
        gutter = max(metrics.horizontalAdvance(s) for s in ("t +88888,888888 s", "23:59:59,999999")) + 12
        for plot in (self.spectrum, self.waterfall):
            plot.vb.setBackgroundColor("#071522")
            plot.hideButtons()
            plot.disableAutoRange()
            plot.setMouseEnabled(x=True, y=False)
            plot.getAxis("left").enableAutoSIPrefix(False)
            plot.getAxis("left").setWidth(gutter)
            for name in ("left", "bottom"):
                axis = plot.getAxis(name)
                axis.setPen("#29465d")
                axis.setTextPen("#bad0e0")
                axis.setTickFont(font)
        self.spectrum.getAxis("left").label.setFont(font)
        self.waterfall.setLabel("bottom", "Fréquence IQ" if self.channel == "A" else "Résidu", units="Hz")
        self.frequency_axis.showLabel(False)
        self._linking = False
        for plot in (self.spectrum, self.waterfall):
            plot.vb.sigXRangeChanged.connect(self._sync_x)
        self.spectrum.getAxis("bottom").setStyle(showValues=False, tickLength=0)
        self.spectrum.getAxis("bottom").setHeight(2)
        self.spectrum.showGrid(x=True, y=True, alpha=.24)
        self.box.selection.connect(self._select)
        self.canvas.scene().sigMouseMoved.connect(self._hover)
        self.canvas.scene().sigMouseClicked.connect(self._click)
        self.curve = self.spectrum.plot()
        self.ghosts = [self.spectrum.plot() for _ in range(4)]
        self.comparison = self.spectrum.plot(pen=pg.mkPen("#ffcc78", width=1.5))
        self.threshold = self.spectrum.addLine(y=0, pen=pg.mkPen("#ff9dad", style=C.Qt.DashLine))
        self.origin_line = self.spectrum.addLine(x=0, pen=pg.mkPen(
            "#ffcc78" if self.channel == "B" else "#8aafbf", style=C.Qt.DotLine))
        self.tag = pg.TextItem(anchor=(0, 1), color="#ffcc78", fill="#413626")
        self.tag.setFont(font)
        self.tag.setZValue(100)
        self.spectrum.addItem(self.tag, ignoreBounds=True)
        self.tag.hide()
        self.ruler = pg.LinearRegionItem(movable=False, pen=pg.mkPen("#ffd37c"), brush=(255, 204, 120, 35))
        self.spectrum.addItem(self.ruler, ignoreBounds=True)
        self.ruler.hide()
        self.image = pg.ImageItem(axisOrder="row-major")
        self.waterfall.addItem(self.image)
        self.holes = W.QGraphicsPathItem()
        self.holes.setPen(pg.mkPen("#ff9dad", width=1, cosmetic=True))
        self.holes.setZValue(5)
        self.holes.setAcceptedMouseButtons(C.Qt.NoButton)
        self.holes.setBrush(G.QBrush(G.QColor("#ff9dad"), C.Qt.BDiagPattern))
        self.waterfall.addItem(self.holes)
        self.region = W.QGraphicsRectItem()
        self.region.setPen(pg.mkPen("#fff2c8"))
        self.region.setBrush(pg.mkBrush(255, 204, 120, 40))
        self.waterfall.addItem(self.region)
        self.marks = self.waterfall.plot(pen=None, symbol="o", symbolSize=9,
                                        symbolPen="#fff6c1", symbolBrush="#a75423")
        self.cross = self.spectrum.addLine(x=0, pen=pg.mkPen("#ffcc78", style=C.Qt.DashLine))
        if self.channel == "A":
            self.band = pg.LinearRegionItem(
                movable=False, brush=(60, 189, 241, 32), pen=pg.mkPen("#4edbea"),
                hoverBrush=(60, 189, 241, 65), hoverPen=pg.mkPen("#f9f8cf", width=2))
            self.band.sigRegionChangeFinished.connect(self._move_band)
            self.band.sigRegionChanged.connect(self._preview_band)
            self.escape = W.QShortcut(G.QKeySequence("Esc"), self, self._escape_band,
                                      context=C.Qt.WidgetWithChildrenShortcut)
            self.escape.setEnabled(False)
            for edge in self.band.lines:
                edge.addMarker("o", position=.5, size=7)
            self.set_adjust(False)
            self.spectrum.addItem(self.band)
            self.band.hide()
            self.envelope = pg.LinearRegionItem(movable=False, pen=None, brush=(255, 204, 120, 40))
            self.spectrum.addItem(self.envelope)
            self.expected_line = self.spectrum.addLine(x=0, pen=pg.mkPen("#ffcc78"))
            self.trajectory = self.waterfall.plot(pen=pg.mkPen("#ffcc78", style=C.Qt.DashLine),
                                                  connect="finite")

    def _sync_x(self, source, limits):
        # The two view boxes share a frequency axis even during a dock resize.
        if self._linking:
            return
        target = self.box if source is self.spectrum.vb else self.spectrum.vb
        self._linking = True
        try:
            target.setXRange(*limits, padding=0)
        finally:
            self._linking = False
        if getattr(self, "last", None) is not None:
            self._summary()
            self._caption()
            self._tag()
            if self.channel == "B" and len(self.last.hz) > 2048:
                self._schedule()

    def _preview_band(self):
        if self.adjust:
            low, high = self.band.getRegion()
            self.summary.setText("Aperçu B")
            self.status.setText(f"Centre {self._frequency((low+high)/2)} · largeur {frequency(high-low)} · Échap annule")

    def _move_band(self):
        low, high = self.band.getRegion()
        if high > low and not self.frozen and self._band_limits != (low, high):
            self.bandChanged.emit(low, high)

    def set_adjust(self, enabled):
        if self.channel != "A":
            return
        self.adjust = bool(enabled and not self.frozen)
        # The main window has a global cancellation shortcut of its own.
        self.escape.setEnabled(self.adjust and not hasattr(self.window(), "cancel_change"))
        self.band.setMovable(self.adjust)
        if not self.adjust:
            self.band.moving = False
        for edge in self.band.lines:
            if not self.adjust:
                edge.moving = False
            edge.clearMarkers()
            if self.adjust:
                edge.addMarker("o", position=.5, size=8)
        if not self.adjust and self._band_limits and not self.frozen:
            self.set_band(*self._band_limits)

    def _escape_band(self):
        self.set_adjust(False)
        self.adjustChanged.emit(False)
        self._summary()
        self.status.setText("Ajustement annulé · inspection")

    def set_band(self, low, high):
        if self.channel == "A" and high > low:
            self._band_limits = (low, high)
            if self.frozen or (self.adjust and (self.band.moving or any(e.moving for e in self.band.lines))):
                return
            with C.QSignalBlocker(self.band):
                self.band.setRegion((low, high))
            self.band.show()

    def set_live(self, enabled):
        self._live = bool(enabled)

    def _change_clock(self, mode):
        self.set_clock(mode)
        self.clockChanged.emit(mode)

    def set_clock(self, mode):
        if self.profile.clock_mode != mode:
            self.restore({"clock_mode": mode})

    def _preview(self, text):
        if text:
            self.fft_label.setText(text)
            self.fft_label.setToolTip(text)
        else:
            self._resolution()

    def review_fft(self, fft, message=""):
        self.rbw.set_review(fft)
        self.fft_label.setVisible(fft is None)
        self.fft_apply.setVisible(fft is not None)
        self.fft_apply.setToolTip(message)
        self._resolution()

    def set_fft(self, fs, fft):
        """Readback only. No configuration request is sent by this method."""
        if fs is not None:
            resolution(fs, fft)
        cfg = (fs, fft)
        if self._fft == cfg and not self.rbw.waiting:
            return
        if self._fft != cfg and self.history.last is not None:
            self._pending_grid = True
        self._fft = cfg
        self._remaining = None
        if self.frozen:
            return
        self.rbw.set_fft(fs, fft)
        if self._pending_grid:
            self._clear_plots()
            self.summary.setText("FFT en cours")
        self.displayed_fft = cfg
        self._resolution()

    def fft_progress(self, remaining_s):
        if self._remaining != remaining_s:
            self._remaining = remaining_s
            if not self.frozen:
                self._resolution()

    def _resolution(self):
        fs, fft = self.displayed_fft
        if fs is None or fft is None:
            self.fft_label.setText("Débit inconnu")
            self.rbw.setEnabled(False)
            self.fft_button.setEnabled(False)
            return
        self.fft_button.setEnabled(not self.frozen)
        if self.rbw.review is not None:
            target = resolution(fs, self.rbw.review)
            text = "Appliquer " + frequency(target.hz)
            full = text + "  ·  FFT " + duration(target.seconds)
            self.fft_apply.setText(full if self.fft_apply.fontMetrics().horizontalAdvance(full) < self.width()-280 else text)
            return
        r = resolution(fs, fft)
        detail = f"ENBW  {frequency(r.enbw)}    ·    FFT  {duration(r.seconds)}    ·    {WINDOWS[fft.window]}"
        if self._remaining and self._remaining > 0 and not self.frozen:
            detail = "FFT en cours · reste " + duration(self._remaining)
            if self.last is None:
                self.status.setText("Première FFT · " + duration(self._remaining)
                                    + " de signal à recevoir sur " + duration(r.seconds))
        self.fft_label.setToolTip(self.rbw.value.toolTip())
        if self.rbw.proposal is not None:
            return
        if self._remaining is None and self.fft_label.fontMetrics().horizontalAdvance(detail) > self.width()-260:
            detail = f"ENBW {frequency(r.enbw)}  ·  {duration(r.seconds)}"
        self.fft_label.setText(detail)

    def _trace_choice(self, name):
        cumulative = name == "Cumul B"
        switched = cumulative != self._show_cumulative
        self._show_cumulative = cumulative
        self.profile = replace(self.profile, show_cumulative=cumulative)
        if switched:
            self._scale = None
        if not cumulative:
            self.restore({"trace": name})
        else:
            self._apply()
            self.flush()
        if switched:
            self.cumulativeChanged.emit(cumulative)

    def set_cumulative(self, enabled):
        if self.channel == "B" and self._show_cumulative != bool(enabled):
            self._show_cumulative = bool(enabled)
            self.profile = replace(self.profile, show_cumulative=self._show_cumulative)
            if not self.frozen:
                self._apply()
                self._scale = None
                self.flush()

    def predict(self, hz, uncertainty=0.):
        self.prediction = None if hz is None else float(hz)
        self.uncertainty = abs(float(uncertainty))

    def settings(self):
        return asdict(self.profile)

    def restore(self, options):
        old = self.profile
        self.profile = p = old.update(options)
        if self.channel == "B" and self._show_cumulative != p.show_cumulative:
            self._show_cumulative = p.show_cumulative
            self.cumulativeChanged.emit(p.show_cumulative)
        if not self.frozen:
            self._apply()
        if old.history != p.history:
            self.history.rows = deque(self.history.rows, maxlen=p.history)
        if (old.seconds, old.line_ffts, old.aggregation) != (p.seconds, p.line_ffts, p.aggregation):
            self.history.rows.clear()
        if old.trace != p.trace or old.db_div != p.db_div or old.auto_scale != p.auto_scale:
            self._scale = None
        self.flush()

    def _apply(self):
        p = self.profile
        with C.QSignalBlocker(self.mode):
            self.mode.setCurrentText("Cumul B" if self._show_cumulative else p.trace)
        self.rf_action.setChecked(p.rf_axis)
        self.clock.update_state(p.clock_mode, p.clock_visible, True)
        self.curve.setPen(pg.mkPen(p.color, width=p.width))
        self.curve.setBrush(pg.mkBrush(*G.QColor(p.color).getRgb()[:3], 40) if p.fill else None)
        for i, trace in enumerate(self.ghosts):
            trace.setPen(pg.mkPen((*G.QColor(p.color).getRgb()[:3], 40 + i * 27)))
        self.threshold.setPos(p.threshold)
        self.threshold.setVisible(p.show_threshold)
        self.spectrum.showGrid(x=p.grid, y=p.grid, alpha=.28)
        self.spectrum.setLabel("left", "Écart en dB" if p.trace == "Écart (dB)" and not self._show_cumulative
                               else "dBFS/Hz", **{"font-size": "10px", "font-family": "Segoe UI", "color": "#bad0e0"})
        self.spectrum.getAxis("left").showLabel(not self._cramped)
        self.spectrum.getAxis("left").setTickSpacing(p.db_div, p.db_div / 2)
        self.image.setLookupTable(p.lut())

    def edit(self, waterfall=False):
        if self._editor is not None:
            self._editor.raise_()
            return
        histogram = None
        if self.image.image is not None:
            raster = self.image.image
            y, x = np.histogram(raster[np.isfinite(raster)], bins=80)
            histogram = (x, y)
        editor = self._editor = DisplayEditor(self, self.profile, histogram)
        if waterfall:
            editor.findChild(W.QTabWidget).setCurrentIndex(1)
        editor.setAttribute(C.Qt.WA_DeleteOnClose)

        def apply():
            previous = self.profile.clock_mode
            self.restore(asdict(editor.profile))
            if previous != self.profile.clock_mode:
                self.clockChanged.emit(self.profile.clock_mode)

        editor.accepted.connect(apply)
        editor.finished.connect(lambda: setattr(self, "_editor", None))
        editor.show()

    def reset(self, *, keep_zoom=False):
        if not keep_zoom:
            self._saved_zoom = None
        elif self.last is not None:
            # An additional RBW request may arrive before the first new FFT.
            # Only replace the saved view when there is a displayed grid.
            lo, hi = self.spectrum.viewRange()[0]
            left, right = self._bounds()
            self._saved_zoom = (lo, hi) if hi-lo < (right-left)*(1-1.e-9) else None
        self.history = History(self.profile)
        self._pending_grid = False
        self._cumulative = None
        self._new_grid = True
        if not self.frozen:
            self._clear_plots()

    def _clear_plots(self):
        self.shown = ()
        self.displayed_cumulative = None
        self.last = self._scale = None
        self._set_axes(None, False)
        self.clock.update_state(self.profile.clock_mode, self.profile.clock_visible, True)
        self.waterfall.getAxis("left").setTicks([])
        self._new_grid = True
        self._drag = False
        self._cursor = None
        self._points = deque(maxlen=2)
        self._selection = None
        self._timer.stop()
        self.summary.setText("En attente")
        self.clock_label.setText("Heure IQ inconnue")
        self.cadence.setText("Waterfall")
        self.ruler.hide()
        self.tag.hide()
        self.status.setText("Clic pour accorder B · Maj + clic pour un repère" if self.channel == "A"
                            else "Clic pour un repère · double-clic pour accorder B")
        self.image.clear()
        self.holes.setPath(G.QPainterPath())
        self.region.hide()
        self.cross.hide()
        for curve in (self.curve, self.comparison, self.marks, *self.ghosts):
            curve.clear()
        if self.channel == "A":
            self.trajectory.clear()
            self.envelope.hide()
            self.expected_line.hide()

    def fit(self):
        self._saved_zoom = None
        self._scale = None
        if self.last is not None:
            self.spectrum.setXRange(*self._bounds(), padding=0)
            self.flush()

    def _bounds(self):
        x = self.last.hz
        half = (x[1] - x[0]) / 2
        return float(x[0] - half), float(x[-1] + half)

    def _visible_bins(self, count):
        """Native bins intersecting the shared view plus one guard bin."""
        left, right = self._bounds()
        lo, hi = self.spectrum.viewRange()[0]
        pitch = (right-left)/count
        start = max(0, min(count-2, math.floor((lo-left)/pitch)-1))
        stop = min(count, max(2, math.ceil((hi-left)/pitch)+1))
        return start, stop

    def clear_trace(self):
        h = self.history
        h.clear_trace()
        self._points.clear()
        self._selection = None
        self.cross.hide()
        self.region.hide()
        self.marks.clear()
        self.comparison.clear()
        if h.last:
            h._trace(h.last, self.profile)
            self.flush()

    def pin(self):
        if self.last is not None:
            self.history.reference = _for_display(self.last.psd, 16384)
            self.overlay(self.last.hz, self.last.psd)
            self.flush()

    def overlay(self, hz, psd):
        if hz is None or psd is None:
            self.comparison.clear()
        else:
            self.comparison.setData(hz, _db(psd))

    def cumulative(self, hz, psd, info=None):
        """Publish a spectral product, independently of display preferences."""
        # A may be refreshed hundreds of times during a single fine FFT of B.
        # A repeated immutable product does not require rasterizing B again.
        if (self._cumulative is not None and info and info.get("record") is not None
                and info["record"] is self._cumulative[2].get("record")
                and info.get("gaps") == self._cumulative[2].get("gaps")):
            return
        if hz is None or psd is None:
            self._cumulative = None
        else:
            self._cumulative = (np.asarray(hz), np.asarray(psd), dict(info or {}))
        # Two-argument calls from earlier clients also select the trace.
        if info is None:
            self.set_cumulative(self._cumulative is not None)
        self._schedule()

    def freeze(self, frozen=True):
        if self.frozen == bool(frozen):
            return
        self.frozen = bool(frozen)
        self.lock.setChecked(self.frozen)
        self.lock.setToolTip("Revenir au direct" if self.frozen else "Geler les deux graphiques de cette vue")
        for widget in (self.mode, self.ref, self.zero, self.options, self.home, self.speed,
                       self.rbw, self.fft_button, self.clock):
            widget.setDisabled(self.frozen)
        for plot in (self.spectrum, self.waterfall):
            plot.setMouseEnabled(x=not self.frozen, y=False)
        if self.frozen:
            if self.last is not None:
                self.last = replace(self.last, hz=self.last.hz.copy(), psd=self.last.psd.copy())
            if self.displayed_cumulative is not None:
                x, y, info = self.displayed_cumulative
                self.displayed_cumulative = (x.copy(), y.copy(), dict(info))
            if self.channel == "A" and self.adjust:
                self._escape_band()
            if self._editor:
                self._editor.reject()
            if self.rbw.editor:
                self.rbw.editor.reject()
            if self.rbw.review is not None:
                self.rbw.reviewCancelled.emit()
            self.rbw.cancel()
            self.rbw.setDisabled(True)
            self._resolution()
            return
        self.rbw.set_fft(*self._fft)
        self.displayed_fft = self._fft
        self._resolution()
        if self.channel == "A" and self._band_limits:
            self.set_band(*self._band_limits)
        self._apply()
        if self.history.last is None or self._pending_grid:
            self._clear_plots()
        self.flush()

    def _schedule(self):
        if not self.frozen and not self._timer.isActive():
            self._timer.start()

    def push(self, row: Spectrum, rf=None, law=None):
        # A queued frame may predate the receiver's current tuning.
        if row.context is not None:
            rf = replace(rf or RF(None), center=row.context.center)
            # A has no digital translation. Preserve the contemporaneous
            # branch-B command separately for historical A → B inspection.
            if self.channel == "B":
                law = row.context.law or law
        last = self.history.last
        previous = self.history.rows[-1] if self.history.rows else None
        boundary = None
        if last is not None:
            changed_grid = self._pending_grid or len(last.hz) != len(row.hz) or last.hz[0] != row.hz[0]
            before, after = last.context, row.context
            restart = (row.start <= last.start or row.t0 <= last.t0
                       or (before is not None and after is not None and
                           (before.origin, before.epoch) != (after.origin, after.epoch)))
            clock = (bool(before) != bool(after) or
                     (after is not None and before is not None and after.clock_changed(before)))
            continuous = (law and previous and previous.law and
                          previous.law.source == law.source == "Antrack/continuous" and
                          previous.law.target == law.target)
            tuning = previous and (rf != previous.rf or
                                   (self.channel == "B" and not continuous and law != previous.law))
            reason = None
            if restart:
                reason = "Nouvelle époque" + (f" {after.epoch}" if after else "")
            elif tuning or changed_grid:
                reason = "Nouvel accord ou nouvelle grille"
            elif clock:
                reason = "Changement d’horloge"
            elif row.segment != last.segment:
                reason = f"Segment {last.segment} → {row.segment}"
            elif row.gap:
                reason = "Rupture signalée par le traitement"
            elif row.start > last.stop:
                reason = "Intervalle absent de la vue"
            else:
                # A coalesced render batch can skip an overlapping window
                # even if adjacent spectra still cover the same IQ range.
                _, fft = self._fft
                if (fft and fft.overlap and fft.n*fft.pad == len(row.hz)
                        and (row.stop-row.start) % fft.n == 0):
                    stride = (row.stop-row.start)//fft.n
                    if row.start-last.start > (fft.n-fft.overlap)*stride:
                        reason = "Fenêtre recouvrante absente de la vue"
            if reason:
                date = after.utc(row.t0) if after else None
                stamp = date.strftime("%Y-%m-%d %H:%M:%S.%f UTC") if date else f"{row.t0:.6f} s"
                boundary = f"{reason} · reprise à {stamp}"
                if previous and not restart and row.start > last.stop:
                    gap = f"{row.start-last.stop:,}".replace(",", " ")
                    boundary += f" · depuis {previous.stamp(previous.t1)} · {gap} positions IQ hors FFT"
                self._new_grid = True
                self._cumulative = None
                # Never stack spectra with different calibrations or ambiguous
                # time coordinates. Keep the dated separator in the new epoch.
                if restart or changed_grid or tuning:
                    self.history = History(self.profile)
        elif row.gap:
            boundary = f"Reprise · {row.t0:.6f} s"
        self._pending_grid = False
        self.history.push(row, self.profile, self.prediction, rf, law, boundary, native=self.channel == "A")
        self._schedule()

    def _set_axes(self, rf, utc):
        q = self.last.q if rf and self.channel == "B" else 0.
        self.frequency_axis.configure(self.channel, rf, q)
        reverse = bool(rf and rf.sigma * math.prod(s for _, s in rf.chain) < 0)
        for vb in (self.box, self.spectrum.vb):
            if vb.xInverted() != reverse:
                vb.invertX(reverse)
        self.utc = utc

    def _shift(self, line):
        # Residual x at line midpoint -> current sky-axis coordinate.
        return line.q - self.frequency_axis.q if self.channel == "B" and self.frequency_axis.rf else 0.

    def _frequency(self, x):
        axis = self.frequency_axis
        if axis.rf:
            return "RF " + number(axis.rf.sky(x, axis.q), 4) + " Hz"
        return ("+" if x >= 0 else "") + number(x, 6) + " Hz"

    def flush(self):
        self._timer.stop()
        if self.frozen or self._drag or self._pending_grid or self.history.last is None:
            return
        self.last = self.history.last
        self.shown = tuple(self.history.rows)
        line = self.shown[-1] if self.shown else None
        rf = line.rf if line and line.rf and line.rf.center is not None else None
        utc = bool(self.profile.utc_axis and line and line.utc(line.mid))
        self._set_axes(rf if self.profile.rf_axis else None, utc)
        if self._new_grid:
            self._new_grid = False
            self._scale = None
            self._selection = None
            self._points.clear()
            self.cross.hide()
            self.comparison.clear()
            bounds = self._saved_zoom or self._bounds()
            self._saved_zoom = None
            self.spectrum.setXRange(*bounds, padding=0)
        self._render_spectrum()
        self._render_waterfall()
        self._draw_points()
        if self._cursor is not None:
            self._hover(self._cursor)

    def _summary(self):
        if self.last is None:
            return
        p = self.profile
        remarks = []
        if p.rf_axis and self.frequency_axis.rf is None:
            remarks.append("RF inconnue")
        if p.utc_axis and not self.utc:
            remarks.append("UTC non qualifiée")
        if self.utc and self.shown:
            remarks.append(self.shown[-1].utc(self.shown[-1].mid).strftime("%Y-%m-%d UTC"))
        left, right = self.spectrum.viewRange()[0]
        if not left <= 0 <= right:
            remarks.insert(0, "Centre hors champ")
        info = []
        if self._show_cumulative:
            if self.displayed_cumulative is not None:
                meta = self.displayed_cumulative[2]
                if meta.get("count") is not None:
                    info.append(f"{meta['count']:,} FFT".replace(",", " "))
                if meta.get("useful_s") is not None:
                    info.append(duration(meta["useful_s"]) + " utiles")
                if meta.get("gaps") is not None:
                    info.append(f"Trous {meta['gaps']}")
                if meta.get("excluded") is not None:
                    info.append(f"Exclusions {meta['excluded']}")
            else:
                info.append("Cumul en attente")
        elif p.trace == "Moyenne visuelle":
            if self.frequency_axis.rf:
                info.append("Axe RF")
            info.append(f"{self.history.trace_count:,} FFT".replace(",", " "))
        if not info and not remarks:
            info.append("Axe RF" if self.frequency_axis.rf else "IQ" if self.channel == "A" else "Résidu")
        hint = ""
        fs, fft = self.displayed_fft
        if self.channel == "B" and fs and fft:
            pixels = max(1, round(self.spectrum.vb.width()*self.canvas.devicePixelRatioF()))
            pitch = (right-left)/pixels
            info.append(frequency(pitch, 2) + "/px")
            if pitch > fs/fft.n:
                hint = ("\nPlusieurs intervalles de RBW par pixel. Zoomez à la molette sur "
                        + frequency(pixels*fs/fft.n, 2) + " ou moins pour un pixel par RBW.")
        caption = " · ".join(remarks + info)
        self.summary.setToolTip(caption + hint + "\nCadrer recentre les deux tracés sans accorder.")
        metrics, width = self.summary.fontMetrics(), self.summary.width()
        parts = remarks + info
        if self._cramped and not remarks:
            parts.insert(0, "RF (MHz)" if self.frequency_axis.rf else
                         ("IQ" if self.channel == "A" else "Résidu") + f" ({self.frequency_axis.native_unit()[1]})")
        while len(parts) > 1 and metrics.horizontalAdvance(" · ".join(parts)) > width:
            parts.pop()
        self.summary.setText(metrics.elidedText(" · ".join(parts), C.Qt.ElideRight, width))

    def _tag(self):
        if self.last is None:
            return
        tag = self.tag
        if self._cramped:
            tag.hide()
            return
        if self.channel == "A":
            if not self.band.isVisible():
                tag.hide()
                return
            x = sum(self.band.getRegion())/2
        else:
            x = 0.
        (left, right), (_, high) = self.spectrum.viewRange()
        if not left <= x <= right:
            tag.hide()
            return
        name = "Canal B" if self.channel == "A" else "Zéro B"
        if tag.toPlainText() != name:
            tag.setText(name)
        fraction = (x-left)/(right-left)
        if self.box.xInverted():
            fraction = 1-fraction
        tag.setAnchor((1.1 if fraction > .72 else -.1, -.2))
        tag.setPos(x, high)
        tag.show()

    def _render_spectrum(self):
        p, row, h = self.profile, self.last, self.history
        self.displayed_cumulative = self._cumulative
        if self.displayed_cumulative is not None:
            hz, psd, info = self.displayed_cumulative
            if (len(hz) != len(row.hz) or len(psd) != len(hz) or hz[0] != row.hz[0]
                    or hz[-1] != row.hz[-1] or info.get("segment", row.segment) != row.segment):
                self.displayed_cumulative = None
        self.displayed_product = ("cumulative" if self._show_cumulative else
                                  "last" if p.trace == "Instantané" else "visual")
        self._summary()
        if self.channel == "A":
            self.expected_line.setVisible(self.prediction is not None)
            self.envelope.setVisible(self.prediction is not None and self.uncertainty > 0)
            if self.prediction is not None:
                self.expected_line.setPos(self.prediction)
                self.envelope.setRegion((self.prediction - self.uncertainty,
                                         self.prediction + self.uncertainty))
        x = row.hz if len(row.hz) <= 16384 else np.linspace(*self._bounds(), 16384, endpoint=False)
        for curve in self.ghosts:
            curve.hide()
        if (self.channel == "B" and len(row.hz) > 16384 and
                (self.displayed_product == "last" or
                 self._show_cumulative and self.displayed_cumulative is not None)):
            power = self.displayed_cumulative[1] if self._show_cumulative else row.psd
            start, stop = self._visible_bins(len(row.hz))
            trace = _db(_for_display(power[start:stop], 16384))
            x = row.hz[start:stop]
            if len(x) > len(trace):
                x = np.linspace(x[0], x[-1], len(trace))
        elif not self._show_cumulative:
            trace = h.trace(p.trace)
            if p.trace == "Persistance":
                for curve, previous in zip(self.ghosts, list(h.echoes)[:-1]):
                    curve.setData(x, _db(previous))
                    curve.show()
        elif self.displayed_cumulative is not None:
            _, power, _ = self.displayed_cumulative
            trace = _db(_for_display(power, 16384))
        else:
            self.curve.clear()
            self.tag.hide()
            return
        if trace is None:
            self.curve.clear()
            self.summary.setText("Épingler une FFT dans Vue")
            return
        base, ceiling = p.base, p.base + 6*p.db_div
        if p.auto_scale:
            margin = p.db_div / 2
            mid = float(np.median(trace))
            peak = float(np.max(trace))
            if self._scale is None or mid < self._scale[0] or peak > self._scale[1]:
                low = math.floor(mid / margin - 1.5) * margin
                high = math.ceil(peak / margin + .5) * margin
                self._scale = (low, max(high, low+2*p.db_div))
            base, ceiling = self._scale
            self.spectrum.getAxis("left").setTickSpacing()
        self.spectrum.setYRange(base, ceiling, padding=0)
        self.curve.setFillLevel(base if p.fill else None)
        self.curve.setData(x, trace)
        self.comparison.setVisible(self._show_cumulative or p.trace != "Écart (dB)")
        self._tag()

    def _render_waterfall(self):
        rows, p = self.shown, self.profile
        if not rows:
            self.image.clear()
            self.holes.setPath(G.QPainterPath())
            self.waterfall.getAxis("left").setTicks([])
            self.status.setText("Waterfall · En attente de nouvelles FFT")
            return
        left, right = self._bounds()
        count = len(rows[-1].values)
        start, stop = self._visible_bins(count) if count > 2048 else (0, count)
        pitch = (right - left) / count
        left, right = left + start*pitch, left + stop*pitch
        z = np.empty((len(rows), min(stop-start, 4096)), np.float32)
        path = G.QPainterPath()
        pixels = None
        for i, line in enumerate(rows):
            if line is None:
                path.addRect(C.QRectF(left, i, right-left, 1.))
                # A separator has no level. Leave it out of the histogram
                # and the colour scale, even when the palette is inverted.
                z[i] = np.nan
            else:
                shift = self._shift(line) / pitch
                if shift:
                    # Interpolate before cropping the source so a drifting
                    # line can cross either edge of a zoomed RF viewport.
                    if pixels is None:
                        pixels = np.arange(count, dtype=float)
                    power = np.interp(pixels[start:stop] - shift, pixels, line.values,
                                      left=np.nan, right=np.nan)
                else:
                    power = line.values[start:stop]
                if len(power) > z.shape[1]:
                    power = _for_display(power, z.shape[1])
                z[i] = _db(power)
        self.holes.setPath(path)
        low, high = p.floor, p.ceiling
        if p.auto_levels:
            sample = z[-24:, ::max(1, z.shape[1] // 512)]
            valid = sample[sample > -300]
            mid = float(np.median(valid)) if valid.size else -100.
            low, high = mid - 8., mid + 13.
        high = low + (high - low) / p.contrast
        self.image.setImage(z, autoLevels=False, levels=(low, high))
        self.image.setRect(left, 0, right - left, len(rows))
        self.box.setYRange(0, len(rows), padding=0)
        self._clock_labels(rows)
        if self.channel == "A":
            pred = [line.expected if line and line.expected is not None else np.nan for line in rows]
            self.trajectory.setData(np.array(pred), np.arange(len(rows))+.5)
        if self._points:
            self._measure_points()
            return
        self._caption()
        breaks = [line.break_before for line in rows if line and line.break_before]
        self.status.setToolTip("\n".join([f"{low:.1f} à {high:.1f} dBFS/Hz",
                                         "Hachures · rupture ou données indisponibles.", *breaks[-5:]]))

    def _axis_title(self):
        if self.frequency_axis.rf:
            return "Fréquence RF au ciel (MHz)"
        _, unit = self.frequency_axis.native_unit()
        return ("Fréquence IQ" if self.channel == "A" else "Fréquence résiduelle") + f" ({unit})"

    def _caption(self):
        if self._points:
            self._measure_points()
        else:
            self.status.setText(self._axis_title())

    def _clock_labels(self, rows):
        p = self.profile
        newest = rows[-1]
        date, source = moment(newest, newest.mid, p.clock_mode, self._live, self.zone)
        self.clock.update_state(p.clock_mode, p.clock_visible, date is not None)
        if not date:
            title = "Heure IQ inconnue"
        elif p.clock_mode == "relative":
            title = "Temps du signal"
        else:
            hint = "PC ≈ " if source == "PC ≈" else ""
            title = hint + "UTC" + offset(date) + " · " + date.strftime("%d/%m/%Y")
        self.clock_label.setToolTip(title + "\n" + details(newest, p.clock_mode, self._live, self.zone))
        text = title if self.clock_label.fontMetrics().horizontalAdvance(title) < self.clock_label.width() else title.split(" · ")[0]
        self.clock_label.setText(text if p.clock_visible else "")
        seconds = duration(p.seconds) if p.seconds else "une FFT"
        fs, fft = self.displayed_fft
        n = newest.count
        if p.line_ffts:
            n, seconds = p.line_ffts, "nombre fixe de FFT"
        elif fs and p.seconds:
            n = max(1, math.floor((p.seconds*fs - fft.n)/(fft.n-fft.overlap) + 1.e-9) + 1)
        breaks = sum(line is None for line in rows)
        self.cadence.setToolTip(f"Waterfall · {p.aggregation.lower()} de {n} FFT par ligne · {seconds}\n"
                                f"Ligne récente en haut · {newest.count} FFT sur {duration(newest.t1-newest.t0)}\n"
                                f"Hachures roses · {breaks} rupture(s) dans la vue. Vérifier Santé du flux.\n"
                                + self._raster_note())
        count = f"{n:,}".replace(",", " ") + " FFT / ligne"
        if p.aggregation == "Maximum":
            count = "Max · " + count
        caption = ("Waterfall  ·  " if self.width() >= 525 else "") + count
        if breaks:
            caption = (f"{breaks} rupture" + ("s" if breaks > 1 else "") if self.width() >= 525
                       else f"×{breaks}") + " · " + count
        self.cadence.setFixedWidth(self.cadence.fontMetrics().horizontalAdvance(caption)+3)
        self.cadence.setText(caption)
        axis = self.waterfall.getAxis("left")
        ticks = []
        if p.clock_visible:
            indices = np.linspace(0, len(rows)-1, min(len(rows), max(2, int(self.box.height()/31)+1)), dtype=int)
            # Use nominal row cadence, not the changing distance between
            # visible ticks or the length of an unfinished average.
            if fs and fft:
                step = n * (fft.n-fft.overlap) / fs
            else:
                step = p.seconds or (p.line_ffts or 1) * (self.last.t1-self.last.t0)
            self._digits = 0 if step >= 1. else min(6, 1 + math.ceil(-math.log10(max(1.e-6, step))))
            dates = [moment(rows[i], rows[i].mid, p.clock_mode, self._live, self.zone)[0]
                     for i in indices if rows[i] is not None]
            self._dst = len({offset(d) for d in dates if d}) > 1
            ticks = [(i+.5, self._tick(rows[i])) for i in indices]
        axis.setTicks([ticks])

    def _raster_note(self):
        height = max(1, round(self.box.height()*self.canvas.devicePixelRatioF()))
        size = len(self.shown)
        if not size:
            return ""
        if height < size:
            return f"Réduction verticale · {size} lignes sur {height} px. Réduire l’historique pour les distinguer."
        return f"Échelle verticale · {size} lignes sur {height} px · {number(height/size, 2)} px par ligne"

    def _tick(self, line):
        return time_label(line, self.profile.clock_mode, self._live, self.zone, self._digits, self._dst)

    def _click(self, event):
        if not self.shown or event.button() != C.Qt.LeftButton:
            return
        point = event.scenePos()
        spectrum = self.spectrum.vb.sceneBoundingRect().contains(point)
        if spectrum:
            line = self.shown[-1]
            x = self.spectrum.vb.mapSceneToView(point).x()
        elif self.box.sceneBoundingRect().contains(point):
            cursor = self.box.mapSceneToView(point)
            line = self._row(cursor.y())
            if line is None:
                self.status.setText("Rupture · aucun signal à accorder")
                return
            x = cursor.x() - self._shift(line)
        else:
            return
        if line is None:
            return
        # Qt delivers a single click before the double click. A has already
        # tuned at that point, so never reapply the bias to a later line.
        if self.channel == "A" and event.double():
            return
        tune = self.channel == "A" or event.double()
        if tune and not (event.modifiers() & C.Qt.ShiftModifier):
            low, high = self._bounds()
            if not low <= x <= high:
                self.status.setText("Hors bande à cette date")
                return
            if spectrum:
                # The last waterfall line can aggregate several FFTs.
                line = replace(line, t0=self.last.t0, t1=self.last.t1, q=self.last.q)
            self.tuneRequested.emit(x, line)
        elif not spectrum or not self.adjust:
            pos = C.QPointF(x + self._shift(line), len(self.shown)-.5) if spectrum else cursor
            self._select(pos, pos, True)

    def line_at(self, t):
        return min((line for line in self.shown if line and line.t0 <= t < line.t1),
                   key=lambda line: abs(line.mid - t), default=None)

    def _row(self, y):
        return self.shown[int(y)] if 0 <= y < len(self.shown) else None

    def leaveEvent(self, event):
        self._cursor = None
        self.ruler.hide()
        self._caption()
        super().leaveEvent(event)

    def _hover(self, pos):
        self._cursor = pos
        if self.last is None or self._drag:
            return
        if self.box.sceneBoundingRect().contains(pos):
            cursor = self.box.mapSceneToView(pos)
            line = self._row(cursor.y())
            if line is None:
                following = self._row(cursor.y() + 1.)
                text = following.break_before if following else None
                self.status.setText(text or "Rupture · pas de sélection sur cette ligne")
                detail = (self.status.text() + "\nHachures roses · séparation sans puissance mesurée. "
                          "Vérifier les pertes IQ et DSP dans Santé du flux.")
                self.status.setToolTip(detail)
                self.canvas.setToolTip(detail)
                self.ruler.hide()
                return
            x = cursor.x()
            left, right = self._bounds()
            if not left <= x - self._shift(line) <= right:
                self.status.setText("Hors bande à cette date")
                self.canvas.setToolTip(self.status.text())
                self.status.setToolTip(self.status.text())
                return
            native = x - self._shift(line)
            hz = self._frequency(x)
            if line.rf and line.rf.center is not None and not self.frequency_axis.rf:
                hz += " · RF " + number(line.rf.sky(native, line.q), 4) + " Hz"
            detail = details(line, self.profile.clock_mode, self._live, self.zone)
            detail += f"\n{hz} · {line.count} FFT · décalage {number(line.q, 6)} Hz"
            if self.channel == "B":
                detail += f" · résidu {number(native, 6)} Hz"
            caption, levels = _line_levels(self.shown, int(cursor.y()))
            detail += "\n" + levels + "\n" + self._raster_note()
            if self.image.levels is not None:
                low, high = self.image.levels
                detail += f"\nÉchelle couleur · {number(low, 1)} à {number(high, 1)} dBFS/Hz"
            text = self._tick(line) + " · " + caption
            if self.status.fontMetrics().horizontalAdvance(hz + " · " + text) < self.status.width():
                text = hz + " · " + text
            self.status.setText(text)
            self.status.setToolTip(detail)
            self.canvas.setToolTip(detail)
            self.ruler.hide()
        elif self.spectrum.vb.sceneBoundingRect().contains(pos):
            cursor = self.spectrum.vb.mapSceneToView(pos)
            x = cursor.x()
            detail = f"{self._frequency(x)} · {number(cursor.y(), 1)} dB"
            fs, cfg = self.displayed_fft
            if fs:
                rbw = fs/cfg.n
                detail += " · RBW " + frequency(rbw)
                left, right = self.spectrum.viewRange()[0]
                self.ruler.setVisible(rbw*self.spectrum.vb.width() >= 2*(right-left))
                if self.ruler.isVisible():
                    self.ruler.setRegion((x-rbw/2, x+rbw/2))
            self.status.setText(detail)
            self.canvas.setToolTip(detail)
        else:
            self.canvas.setToolTip("")
            self.ruler.hide()
            self._cursor = None
            self._caption()

    def _select(self, first, last, done):
        self._drag = not done
        self.region.setRect(C.QRectF(first, last).normalized())
        self.region.show()
        if not done:
            return
        if not self.shown:
            return
        if first.y() > last.y():
            first, last = last, first
        a, b = self._row(first.y()), self._row(last.y())
        if a is None or b is None or None in self.shown[int(first.y()):int(last.y())+1]:
            self.region.hide()
            self.status.setText("Sélection hors données ou traversant une rupture")
            return
        low, high = self._bounds()
        f0, f1 = first.x() - self._shift(a), last.x() - self._shift(b)
        if self.frequency_axis.rf and not (low <= f0 <= high and low <= f1 <= high):
            self.region.hide()
            self.status.setText("Sélection RF hors de la bande reçue")
            return
        f0, f1 = (max(low, min(high, f)) for f in (f0, f1))
        self._selection = (a, b, f0, f1)
        self.mark(f0, a.mid)
        if first != last:
            self.mark(f1, b.mid)
        self.selected.emit(f0, f1, a.t0, b.t1)

    def mark(self, hz, t):
        self._cursor = None
        self._points.append((hz, t))
        self.cross.setPos(hz)
        self.cross.show()
        self._draw_points()
        self._measure_points()

    def _measure_points(self):
        if len(self._points) == 1:
            f, t = self._points[-1]
            line = self.line_at(t)
            x = f + self._shift(line) if line else f
            when = self._tick(line) if line else number(t, 6) + " s"
            self.status.setText(f"{self._axis_title()}    ·    Repère {self._frequency(x)}")
            self.status.setToolTip(f"{self._frequency(x)}    ·    {when}")
        if len(self._points) == 2:
            (f0, t0), (f1, t1) = self._points
            df, dt = f1 - f0, t1 - t0
            name = "Δf"
            if self.frequency_axis.rf:
                a, b = self.line_at(t0), self.line_at(t1)
                if a and b:
                    df = b.rf.sky(f1, b.q) - a.rf.sky(f0, a.q)
                    name = "ΔRF"
            slope = f"{df/dt:+.5g} Hz/s" if dt else "pente indéfinie"
            self.status.setText(f"{name} {df:+.5g} Hz    ·    Δt {dt:+.5g} s    ·    {slope}")
            if self.last is not None:
                self.status.setToolTip(self.measure(f0, f1))

    def measure(self, f0, f1):
        """Read the true last input PSD, never the displayed raster or held trace."""
        x, psd = self.last.hz, self.last.psd
        left, right = sorted((f0, f1))
        inside = (x >= left) & (x <= right)
        if not inside.any():
            return "Aucun centre de bin dans cette bande"
        dx = float(x[1] - x[0])
        span = max(right-left, dx*8)
        side = ((x >= left-span) & (x <= right+span) & ~inside)
        power = float(psd[inside].sum()) * dx
        noise = f"{np.mean(psd[side]):.5g} FS/Hz" if side.any() else "indisponible"
        return f"Dernière FFT, bins entiers · puissance {power:.5g} FS · fond latéral brut {noise}"

    def _draw_points(self):
        positions = {id(line): i for i, line in enumerate(self.shown) if line}
        if self._points:
            f, t = self._points[-1]
            line = self.line_at(t)
            self.cross.setPos(f + self._shift(line) if line else f)
        dots = [(f + self._shift(line), positions[id(line)]+.5) for f, t in self._points
                if (line := self.line_at(t)) is not None]
        if dots:
            x, y = zip(*dots)
            self.marks.setData(x, y)
        else:
            self.marks.clear()
        self.region.hide()
        if self._selection:
            a, b, f0, f1 = self._selection
            if id(a) in positions and id(b) in positions:
                f0, f1 = f0 + self._shift(a), f1 + self._shift(b)
                self.region.setRect(C.QRectF(min(f0, f1), positions[id(a)], abs(f1-f0),
                                             positions[id(b)] - positions[id(a)] + 1))
                self.region.show()
