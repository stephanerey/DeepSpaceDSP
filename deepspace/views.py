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
from .dsp import Spectrum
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
    def __init__(self, profile):
        self.rows = deque(maxlen=profile.history)
        self.trace_count = 0
        self.last = None
        self.reference = None
        self.echoes = deque(maxlen=5)

    def push(self, row, profile, expected, rf, law, boundary):
        if boundary:
            self.rows.append(None)
            self.clear_trace()
        self._trace(row, profile)
        self.last = row
        interval = Line(row.start, row.stop, row.radius, row.segment, row.t0, row.t1,
                        row.q, 1, _for_display(row.psd, 2048), expected,
                        row.context, rf, law, boundary)
        previous = self.rows[-1] if self.rows else None
        if (previous and profile.seconds and row.t1 <= previous.t0 + profile.seconds + 1.e-9
                and (law is None or law.valid(previous.t0))):
            n = previous.count + 1
            if profile.aggregation == "Maximum":
                p = np.maximum(previous.values, interval.values)
            else:
                p = previous.values + (interval.values - previous.values) / n
            mid = (previous.t0 + interval.t1) * .5
            q = (float(law.evaluate(mid)[0]) if law is not None and law.valid(mid)
                 else previous.q + (interval.q - previous.q) / n)
            self.rows[-1] = replace(interval, t0=previous.t0, start=previous.start,
                                    count=n, values=p, q=q, break_before=previous.break_before)
        else:
            self.rows.append(interval)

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
        values = {"Moyenne": self.mean, "Minimum": self.low, "Maximum": self.high,
                  "Décroissance": self.decay, "Référence": reference}
        return _db(values.get(mode, self.now))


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
        self.rf, self.q = rf, q
        self.picture = None
        self.update()

    def tickStrings(self, values, scale, spacing):
        if not self.rf:
            return super().tickStrings(values, scale, spacing)
        digits = max(6, min(12, 6 - math.floor(math.log10(max(1.e-6, spacing)))))
        return [f"{self.rf.sky(v, self.q)/1.e6:.{digits}f}" for v in values]

    def tickSpacing(self, minVal, maxVal, size):
        if not self.rf or maxVal == minVal:
            return super().tickSpacing(minVal, maxVal, size)
        # Leave space for the full receiver frequency even in a narrow dock.
        width = abs(maxVal - minVal) / max(1, int(size / 130))
        scale = 10 ** math.floor(math.log10(width))
        step = next(x * scale for x in (1, 2, 5, 10) if x * scale >= width)
        return [(step, 0.)]


class SelectionBox(pg.ViewBox):
    """Left drag selects in the waterfall. Retain the normal wheel zoom."""
    selection = C.pyqtSignal(object, object, bool)

    def mouseClickEvent(self, ev):
        if ev.button() == C.Qt.LeftButton:
            ev.accept()
            p = self.mapToView(ev.pos())
            self.selection.emit(p, p, True)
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
    bandChanged = C.pyqtSignal(float, float)

    def __init__(self, channel, parent=None):
        super().__init__(parent)
        if channel not in ("A", "B"):
            raise ValueError("Vue A ou B attendue")
        self.channel = channel
        self.setObjectName("scope" + channel)
        self.profile = Appearance() if channel == "A" else Appearance(color="#74e5b9", seconds=60.)
        self.frozen = False
        self.prediction = None
        self.uncertainty = 0.
        self._drag = False
        self._timer = C.QTimer(self, singleShot=True, interval=80)
        self._timer.timeout.connect(self.flush)
        self._layout()
        self._graphics()
        self._apply()
        self.reset()

    def _layout(self):
        outer = W.QVBoxLayout(self)
        outer.setContentsMargins(5, 3, 5, 3)
        outer.setSpacing(3)
        toolbar = W.QHBoxLayout()
        toolbar.setSpacing(4)
        outer.addLayout(toolbar)
        self.mode = W.QComboBox()
        self.mode.addItems(TRACES)
        self.mode.setToolTip("Trace affichée · la moyenne porte sur les FFT reçues par la vue")
        self.mode.currentTextChanged.connect(lambda value: self.restore({"trace": value}))
        toolbar.addWidget(self.mode)

        def tool(label, help_text, callback, check=False):
            button = W.QToolButton()
            button.setText(label)
            button.setToolTip(help_text)
            button.setCheckable(check)
            button.clicked.connect(callback)
            toolbar.addWidget(button)
            return button

        self.ref = tool("Réf.", "Épingler la dernière FFT comme référence", self.pin)
        self.zero = tool("RAZ", "Réinitialiser les traces et marqueurs", self.clear_trace)
        toolbar.addStretch()
        self.lock = tool("Figer", "Geler les deux graphiques de cette vue", self.freeze, True)
        self.lock.setStyleSheet("QToolButton:checked {background:#ffcc78; color:#071522;}")
        self.home = tool("Cadrer", "Rétablir la largeur reçue et l’échelle", self.fit)
        self.options = tool("Réglages", "Palette, durée par ligne, niveaux et traces", self.edit)
        self.summary = W.QLabel()
        self.status = W.QLabel()
        for label in (self.summary, self.status):
            label.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Fixed)
            label.setStyleSheet("color:#b4cde1; font-size:12px; padding: 1px 3px")
        outer.addWidget(self.summary)
        self.canvas = pg.GraphicsLayoutWidget()
        self.canvas.setBackground("#071522")
        self.canvas.ci.layout.setContentsMargins(1, 2, 4, 1)
        self.canvas.ci.layout.setSpacing(2)
        self.canvas.setMinimumSize(250, 165)
        outer.addWidget(self.canvas, 1)
        outer.addWidget(self.status)

    def _graphics(self):
        self.box = SelectionBox(enableMenu=False)
        self.spectrum = self.canvas.addPlot(row=0, col=0, enableMenu=False)
        self.frequency_axis = FrequencyAxis(orientation="bottom")
        self.waterfall = self.canvas.addPlot(row=1, col=0, viewBox=self.box, enableMenu=False,
                                            axisItems={"bottom": self.frequency_axis})
        for plot in (self.spectrum, self.waterfall):
            plot.hideButtons()
            plot.disableAutoRange()
            plot.setMouseEnabled(x=True, y=False)
            plot.getAxis("left").setWidth(71)
            for name in ("left", "bottom"):
                axis = plot.getAxis(name)
                axis.setPen("#29465d")
                axis.setTextPen("#a9c5d6")
        self.spectrum.setLabel("left", "dBFS/Hz")
        self.waterfall.setLabel("left", "Temps", units="s")
        self.waterfall.setLabel("bottom", "Fréquence IQ" if self.channel == "A" else "Résidu", units="Hz")
        self.waterfall.getAxis("left").enableAutoSIPrefix(False)
        self._linking = False
        for plot in (self.spectrum, self.waterfall):
            plot.vb.sigXRangeChanged.connect(self._sync_x)
        self.spectrum.getAxis("bottom").setStyle(showValues=False, tickLength=0)
        self.spectrum.getAxis("bottom").setHeight(2)
        self.spectrum.showGrid(x=True, y=True, alpha=.24)
        self.box.selection.connect(self._select)
        self.canvas.scene().sigMouseMoved.connect(self._hover)
        self.curve = self.spectrum.plot()
        self.ghosts = [self.spectrum.plot() for _ in range(4)]
        self.comparison = self.spectrum.plot(pen=pg.mkPen("#ffcc78", width=1.5))
        self.threshold = self.spectrum.addLine(y=0, pen=pg.mkPen("#ff9dad", style=C.Qt.DashLine))
        self.spectrum.addLine(x=0, pen=pg.mkPen("#b1cde3", style=C.Qt.DotLine))
        self.image = pg.ImageItem(axisOrder="row-major")
        self.waterfall.addItem(self.image)
        self.holes = W.QGraphicsPathItem()
        self.holes.setPen(pg.mkPen("#ff9dad"))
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
                brush=(60, 189, 241, 40), pen=pg.mkPen("#4edbea"),
                hoverBrush=(60, 189, 241, 65), hoverPen=pg.mkPen("#f9f8cf", width=2))
            self.band.sigRegionChangeFinished.connect(self._move_band)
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

    def _move_band(self):
        low, high = self.band.getRegion()
        if high > low:
            self.bandChanged.emit(low, high)

    def set_band(self, low, high):
        if self.channel == "A" and high > low:
            with C.QSignalBlocker(self.band):
                self.band.setRegion((low, high))
            self.band.show()

    def predict(self, hz, uncertainty=0.):
        self.prediction = None if hz is None else float(hz)
        self.uncertainty = abs(float(uncertainty))

    def settings(self):
        return asdict(self.profile)

    def restore(self, options):
        old = self.profile
        self.profile = p = old.update(options)
        self._apply()
        if old.history != p.history:
            self.history.rows = deque(self.history.rows, maxlen=p.history)
        if (old.seconds, old.aggregation) != (p.seconds, p.aggregation):
            self.history.rows.clear()
        if old.trace != p.trace or old.db_div != p.db_div or old.auto_scale != p.auto_scale:
            self._scale = None
        self.flush()

    def _apply(self):
        p = self.profile
        with C.QSignalBlocker(self.mode):
            self.mode.setCurrentText(p.trace)
        self.curve.setPen(pg.mkPen(p.color, width=p.width))
        self.curve.setBrush(pg.mkBrush(*G.QColor(p.color).getRgb()[:3], 40) if p.fill else None)
        for i, trace in enumerate(self.ghosts):
            trace.setPen(pg.mkPen((*G.QColor(p.color).getRgb()[:3], 40 + i * 27)))
        self.threshold.setPos(p.threshold)
        self.threshold.setVisible(p.show_threshold)
        self.spectrum.showGrid(x=p.grid, y=p.grid, alpha=.28)
        self.spectrum.setLabel("left", "Écart en dB" if p.trace == "Écart (dB)" else "dBFS/Hz")
        self.spectrum.getAxis("left").setTickSpacing(p.db_div, p.db_div / 2)
        self.image.setLookupTable(p.lut())

    def edit(self):
        histogram = None
        if self.image.image is not None:
            raster = self.image.image
            y, x = np.histogram(raster[np.isfinite(raster)], bins=80)
            histogram = (x, y)
        editor = DisplayEditor(self, self.profile, histogram)
        if editor.exec_() == W.QDialog.Accepted:
            self.restore(asdict(editor.profile))
        editor.deleteLater()

    def reset(self):
        self.history = History(self.profile)
        self.shown = ()
        self._set_axes(None, False)
        self.waterfall.getAxis("left").setTicks([])
        self.last = self._scale = self._cumulative = None
        self._new_grid = True
        self._drag = False
        self._points = deque(maxlen=2)
        self._selection = None
        self._timer.stop()
        self.summary.setText("En attente d’une FFT complète")
        self.status.setText("Waterfall   ·   Cliquer ou glisser pour sélectionner une zone")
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
        self._scale = None
        if self.last is not None:
            self.spectrum.setXRange(*self._bounds(), padding=0)
            self.flush()

    def _bounds(self):
        x = self.last.hz
        half = (x[1] - x[0]) / 2
        return float(x[0] - half), float(x[-1] + half)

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

    def cumulative(self, hz, psd):
        if hz is None or psd is None:
            self._cumulative = None
        else:
            self._cumulative = (np.asarray(hz), np.asarray(psd))
        self._schedule()

    def freeze(self, frozen=True):
        self.frozen = bool(frozen)
        self.lock.setChecked(self.frozen)
        # Keep the button width unchanged. A relayout would move frozen pixels.
        self.lock.setToolTip("Revenir au direct" if self.frozen else "Geler les deux graphiques de cette vue")
        for widget in (self.mode, self.ref, self.zero, self.options, self.home):
            widget.setDisabled(self.frozen)
        for plot in (self.spectrum, self.waterfall):
            plot.setMouseEnabled(x=not self.frozen, y=False)
        if self.channel == "A":
            self.band.setMovable(not self.frozen)
        if not self.frozen:
            self.flush()

    def _schedule(self):
        if not self.frozen and not self._timer.isActive():
            self._timer.start()

    def push(self, row: Spectrum, rf=None, law=None):
        # A queued frame may predate the receiver's current tuning.
        if row.context is not None:
            rf = replace(rf or RF(None), center=row.context.center)
            law = row.context.law or law
        if self.channel == "A":
            law = None
        last = self.history.last
        previous = self.history.rows[-1] if self.history.rows else None
        boundary = None
        if last is not None:
            changed_grid = len(last.hz) != len(row.hz) or last.hz[0] != row.hz[0]
            before, after = last.context, row.context
            restart = (row.start <= last.start or row.t0 <= last.t0
                       or (before is not None and after is not None and
                           (before.origin, before.epoch) != (after.origin, after.epoch)))
            clock = (bool(before) != bool(after) or
                     (after is not None and before is not None and after.clock_changed(before)))
            continuous = (law and previous and previous.law and
                          previous.law.source == law.source == "Antrack/continuous" and
                          previous.law.target == law.target)
            tuning = previous and (rf != previous.rf or (not continuous and law != previous.law))
            reason = None
            if restart:
                reason = "Nouvelle époque" + (f" {after.epoch}" if after else "")
            elif tuning or changed_grid:
                reason = "Nouvel accord ou nouvelle grille"
            elif clock:
                reason = "Changement d’horloge"
            elif row.segment != last.segment:
                reason = f"Segment {last.segment} → {row.segment}"
            elif row.gap or row.start > last.stop:
                reason = "Rupture entre FFT"
            if reason:
                date = after.utc(row.t0) if after else None
                stamp = date.strftime("%Y-%m-%d %H:%M:%S.%f UTC") if date else f"{row.t0:.6f} s"
                boundary = f"{reason} · reprise à {stamp}"
                if previous and not restart and row.start > last.stop:
                    boundary += f" · depuis {previous.stamp(previous.t1)}"
                self._new_grid = True
                self._cumulative = None
                # Never stack spectra with different calibrations or ambiguous
                # time coordinates. Keep the dated separator in the new epoch.
                if restart or changed_grid or tuning:
                    self.history = History(self.profile)
        elif row.gap:
            boundary = f"Reprise · {row.t0:.6f} s"
        self.history.push(row, self.profile, self.prediction, rf, law, boundary)
        self._schedule()

    def _set_axes(self, rf, utc):
        q = self.last.q if rf and self.channel == "B" else 0.
        self.frequency_axis.configure(self.channel, rf, q)
        reverse = bool(rf and rf.sigma * math.prod(s for _, s in rf.chain) < 0)
        for vb in (self.box, self.spectrum.vb):
            if vb.xInverted() != reverse:
                vb.invertX(reverse)
        if getattr(self, "utc", None) != utc:
            self.utc = utc
            for plot in (self.spectrum, self.waterfall):
                plot.getAxis("left").setWidth(130 if utc else 82)
            self.waterfall.setLabel("left", "UTC" if utc else "Temps", units="" if utc else "s")

    def _shift(self, line):
        # Residual x at line midpoint -> current sky-axis coordinate.
        return line.q - self.frequency_axis.q if self.channel == "B" and self.frequency_axis.rf else 0.

    def _frequency(self, x):
        axis = self.frequency_axis
        if axis.rf:
            return f"RF {axis.rf.sky(x, axis.q):.4f} Hz"
        return f"{x:+.7g} Hz"

    def flush(self):
        self._timer.stop()
        if self.frozen or self._drag or self.history.last is None:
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
            self.spectrum.setXRange(*self._bounds(), padding=0)
        self._render_spectrum()
        self._render_waterfall()
        self._draw_points()

    def _render_spectrum(self):
        p, row, h = self.profile, self.last, self.history
        interval = row.t1 - row.t0
        step = row.hz[1] - row.hz[0]
        info = []
        if p.rf_axis and not self.frequency_axis.rf:
            info.append("RF inconnue")
        if p.utc_axis and not self.utc:
            info.append("UTC non qualifiée")
        if self.utc:
            line = self.shown[-1]
            info.append(line.utc(line.mid).strftime("%Y-%m-%d UTC"))
        if self._cumulative is not None:
            info.append("Cumul")
        info.extend([f"FFT {interval:.4g} s", f"Δf {step:.5g} Hz", f"ENBW {row.enbw:.5g} Hz"])
        self.summary.setText("   ·   ".join(info))
        self.summary.setToolTip(self.summary.text())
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
        if self._cumulative is None:
            trace = h.trace(p.trace)
            if p.trace == "Persistance":
                for curve, previous in zip(self.ghosts, list(h.echoes)[:-1]):
                    curve.setData(x, _db(previous))
                    curve.show()
        else:
            x, power = self._cumulative
            trace = _db(power)
        if trace is None:
            self.curve.clear()
            self.summary.setText("Utilisez « Réf. » pour épingler une FFT")
            return
        base = p.base
        if p.auto_scale:
            if self._scale is None:
                self._scale = p.db_div * math.floor(float(np.median(trace)) / p.db_div - 1.5)
            peak = float(np.max(trace))
            if peak > self._scale + 6 * p.db_div:
                self._scale = p.db_div * math.ceil(peak / p.db_div - 5.5)
            base = self._scale
        self.spectrum.setYRange(base, base + 6 * p.db_div, padding=0)
        self.curve.setFillLevel(base if p.fill else None)
        self.curve.setData(x, trace)
        self.comparison.setVisible(p.trace != "Écart (dB)")

    def _render_waterfall(self):
        rows, p = self.shown, self.profile
        if not rows:
            self.image.clear()
            self.holes.setPath(G.QPainterPath())
            self.waterfall.getAxis("left").setTicks([])
            self.status.setText("Waterfall · En attente de nouvelles FFT")
            return
        left, right = self._bounds()
        z = np.empty((len(rows), len(rows[-1].values)), np.float32)
        path = G.QPainterPath()
        pixels = np.arange(z.shape[1], dtype=float)
        pitch = (right - left) / len(pixels)
        for i, line in enumerate(rows):
            if line is None:
                path.addRect(C.QRectF(left, i, right-left, 1.))
                z[i] = -300.
            else:
                shift = self._shift(line) / pitch
                if shift:
                    # Only the display copy is interpolated, in linear power.
                    power = np.interp(pixels - shift, pixels, line.values, left=np.nan, right=np.nan)
                    z[i] = _db(power)
                else:
                    z[i] = _db(line.values)
        self.holes.setPath(path)
        low, high = p.floor, p.ceiling
        if p.auto_levels:
            sample = z[-24:, ::max(1, z.shape[1] // 512)]
            valid = sample[sample > -300]
            mid = float(np.median(valid)) if valid.size else -100.
            low, high = mid - 10., mid + 19.
        high = low + (high - low) / p.contrast
        self.image.setImage(z, autoLevels=False, levels=(low, high))
        self.image.setRect(left, 0, right - left, len(rows))
        self.box.setYRange(0, len(rows), padding=0)
        indices = np.linspace(0, len(rows)-1, min(len(rows), max(1, int(self.box.height()/38))), dtype=int)
        ticks = [(i+.5, self._tick(rows[i])) for i in indices]
        self.waterfall.getAxis("left").setTicks([ticks])
        if self.channel == "A":
            pred = [line.expected if line and line.expected is not None else np.nan for line in rows]
            self.trajectory.setData(np.array(pred), np.arange(len(rows))+.5)
        cadence = f"{p.seconds:g} s" if p.seconds else "1 FFT"
        if self._points:
            self._measure_points()
            return
        stamp = self._tick(rows[-1]) + " UTC" if self.utc else f"{rows[-1].t1:.3f} s"
        breaks = [line.break_before for line in rows if line and line.break_before]
        self.status.setText(f"{p.aggregation} / {cadence}   ·   {stamp}   ·   {low:.0f} à {high:.0f} dBFS/Hz"
                            + (f"   ·   {len(breaks)} rupture(s)" if breaks else ""))
        self.status.setToolTip("\n".join(["Chaque ligne est datée au milieu de son intervalle.",
                                         "Hachures · rupture ou données indisponibles.", *breaks[-5:]]))

    def _tick(self, line):
        if line is None:
            return "×"
        if not self.utc:
            return f"{line.mid:.7g}"
        instant = line.utc(line.mid)
        if instant is None:
            return "—"
        label = instant.strftime("%H:%M:%S.%f")
        return label[:-3] if line.t1 - line.t0 >= .001 else label

    def line_at(self, t):
        return min((line for line in self.shown if line and line.t0 <= t < line.t1),
                   key=lambda line: abs(line.mid - t), default=None)

    def _row(self, y):
        return self.shown[int(y)] if 0 <= y < len(self.shown) else None

    def _hover(self, pos):
        if self.last is None or self._drag:
            return
        if self.box.sceneBoundingRect().contains(pos):
            cursor = self.box.mapSceneToView(pos)
            line = self._row(cursor.y())
            if line is None:
                following = self._row(cursor.y() + 1.)
                text = following.break_before if following else None
                self.status.setText(text or "Rupture · pas de sélection sur cette ligne")
                self.status.setToolTip(self.status.text())
                return
            x = cursor.x()
            left, right = self._bounds()
            if not left <= x - self._shift(line) <= right:
                self.status.setText("Hors bande à cette date")
                return
            stamp = (self._tick(line) + " UTC" if self.utc else f"{line.t0:.4f} à {line.t1:.4f} s")
            self.status.setText(f"{self._frequency(x)}   ·   {stamp}   ·   {line.count} FFT   ·   q {line.q:+.5g} Hz")
            detail = f"{line.stamp(line.t0)} à {line.stamp(line.t1)} · {line.segment}"
            if line.context and line.context.uncertainty is not None:
                detail += f" · incertitude UTC {line.context.uncertainty:g} s"
            self.status.setToolTip(detail)
        elif self.spectrum.vb.sceneBoundingRect().contains(pos):
            cursor = self.spectrum.vb.mapSceneToView(pos)
            self.status.setText(f"Curseur   {self._frequency(cursor.x())}    ·    {cursor.y():.1f} dB")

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
            when = self._tick(line) + " UTC" if self.utc and line else f"{t:.5g} s"
            self.status.setText(f"Repère   {self._frequency(x)}    ·    {when}")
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
