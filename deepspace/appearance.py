"""Visual controls shared by the two receiver displays. No acquisition state."""
from __future__ import annotations

from dataclasses import dataclass, fields, replace
import math

import pyqtgraph as pg
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W


def app_icon() -> G.QIcon:
    """A small dish observing a star, drawn at each display density."""
    icon = G.QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        bitmap = G.QPixmap(size, size)
        bitmap.fill(C.Qt.transparent)
        p = G.QPainter(bitmap)
        p.setRenderHint(G.QPainter.Antialiasing)
        p.scale(size / 64, size / 64)
        p.setPen(C.Qt.NoPen)
        p.setBrush(G.QColor("#102c45"))
        p.drawRoundedRect(C.QRectF(1, 1, 62, 62), 14, 14)
        p.setBrush(G.QColor("#74e5b9"))
        p.drawPolygon(G.QPolygonF([
            C.QPointF(x, y) for x, y in [(46, 6), (49, 14), (57, 17), (49, 20),
                                           (46, 28), (43, 20), (35, 17), (43, 14)]
        ]))
        p.setPen(G.QPen(G.QColor("#dceaf4"), 3, cap=C.Qt.RoundCap))
        p.drawLine(18, 53, 37, 53)
        p.drawLine(27, 52, 23, 41)
        p.drawLine(26, 37, 34, 29)
        p.setPen(C.Qt.NoPen)
        p.setBrush(G.QColor("#39d5e4"))
        arc = G.QPainterPath(C.QPointF(12, 17))
        arc.cubicTo(4, 36, 23, 55, 45, 45)
        arc.closeSubpath()
        p.drawPath(arc)
        p.end()
        icon.addPixmap(bitmap)
    return icon


PALETTES = {
    "Océan": ("#050f21", "#112b54", "#15599b", "#22c0db", "#a2f9da", "#ffe795"),
    "Aurore": ("#080e23", "#362a74", "#80378b", "#d34f83", "#ffae6c", "#fff3c6"),
    "Thermique": ("#070a12", "#481b64", "#b6244b", "#ef6e21", "#ffdd65", "#ffffff"),
    "Monochrome": ("#070d1d", "#dceaf4"),
}
TRACES = ("Instantané", "Moyenne visuelle", "Minimum", "Maximum", "Décroissance",
          "Persistance", "Référence", "Écart (dB)")
LIMITS = {
    "line_ffts": (0, 2_000_000),
    "width": (1, 4), "decay": (0.01, 100.), "db_div": (1, 30),
    "base": (-300., 100.), "threshold": (-300., 100.),
    "floor": (-300., 100.), "ceiling": (-300., 100.),
    "contrast": (0.1, 5.), "seconds": (0., 3600.), "history": (2, 1024),
}


@dataclass(frozen=True)
class Appearance:
    version: int = 1
    trace: str = "Instantané"
    show_cumulative: bool = False
    color: str = "#39d5e4"
    width: int = 1
    decay: float = 6.
    grid: bool = True
    fill: bool = True
    db_div: int = 10
    base: float = -90.
    threshold: float = -25.
    show_threshold: bool = False
    auto_scale: bool = True
    palette: str = "Océan"
    ticks: tuple = ()
    auto_levels: bool = True
    floor: float = -85.
    ceiling: float = -35.
    contrast: float = 1.
    seconds: float = 0.
    history: int = 180
    line_ffts: int = 0
    aggregation: str = "Moyenne"
    rf_axis: bool = False
    utc_axis: bool = False
    clock_visible: bool = True
    clock_mode: str = "local"

    def update(self, options: dict):
        if not isinstance(options, dict) or set(options).difference(f.name for f in fields(self)):
            raise ValueError("Champs d’affichage inconnus")
        options = dict(options)
        if "clock_mode" in options:
            if options["clock_mode"] not in ("local", "utc", "relative"):
                raise ValueError("Référentiel horaire inconnu")
            options["utc_axis"] = options["clock_mode"] == "utc"
        elif "utc_axis" in options:
            options["clock_mode"] = "utc" if options["utc_axis"] else "relative"
        if "seconds" in options:
            options.setdefault("line_ffts", 0)
        if options.get("trace") == "Moyenne":
            options["trace"] = "Moyenne visuelle"
        obj = replace(self, **options)
        if type(obj.version) is not int or obj.version != 1:
            raise ValueError("Version du profil d’affichage incompatible")
        for field in fields(self):
            value = getattr(obj, field.name)
            if type(field.default) is bool and type(value) is not bool:
                raise ValueError(f"{field.name} attend un booléen")
            if field.name in LIMITS:
                lo, hi = LIMITS[field.name]
                if (type(value) not in (int, float) or
                        (type(field.default) is int and type(value) is not int) or
                        not math.isfinite(value) or not lo <= value <= hi):
                    raise ValueError(f"{field.name} doit être compris entre {lo} et {hi}")
        if (obj.palette not in (*PALETTES, "Personnalisée") or obj.trace not in TRACES
                or obj.aggregation not in ("Moyenne", "Maximum")):
            raise ValueError("Palette, trace ou agrégation inconnue")
        if obj.floor >= obj.ceiling:
            raise ValueError("Le plafond doit dépasser le plancher du waterfall")
        if not isinstance(obj.color, str) or not G.QColor(obj.color).isValid():
            raise ValueError("Couleur de spectre inconnue")
        if obj.palette == "Personnalisée":
            try:
                ticks = tuple(sorted((float(x), str(c)) for x, c in obj.ticks))
                if (not 2 <= len(ticks) <= 64 or
                        any(not 0 <= x <= 1 or not G.QColor(c).isValid() for x, c in ticks) or
                        any(a[0] >= b[0] for a, b in zip(ticks, ticks[1:]))):
                    raise ValueError
            except (TypeError, ValueError):
                raise ValueError("Choisir de 2 à 64 couleurs à des positions distinctes") from None
            return replace(obj, ticks=ticks)
        return replace(obj, ticks=())

    def gradient(self):
        if self.palette == "Personnalisée":
            return self.ticks
        colors = PALETTES[self.palette]
        return tuple((i / (len(colors) - 1), color) for i, color in enumerate(colors))

    def lut(self):
        pos, colors = zip(*self.gradient())
        return pg.ColorMap(pos, [G.QColor(c).getRgb() for c in colors]).getLookupTable(nPts=256)


class DisplayEditor(W.QDialog):
    """Edit a temporary rendering profile. The signal path never sees these options."""

    def __init__(self, parent, profile: Appearance, histogram=None):
        super().__init__(parent)
        self.setWindowTitle("Affichage · Vue " + parent.channel)
        self.setMinimumWidth(365)
        self.profile = profile
        self.readers = {}
        layout = W.QVBoxLayout(self)
        tabs = W.QTabWidget()
        layout.addWidget(tabs)
        spectrum, waterfall = W.QWidget(), W.QWidget()
        tabs.addTab(spectrum, "Spectre")
        tabs.addTab(waterfall, "Waterfall")
        self.form = W.QFormLayout(spectrum)
        self.form.setContentsMargins(14, 14, 14, 14)
        self.form.setVerticalSpacing(12)
        self.color = W.QPushButton()
        self.color.clicked.connect(self._select_color)
        self._use_color(profile.color)
        self.form.addRow("Couleur", self.color)
        self._number("width", "Épaisseur", " px")
        self._number("decay", "Décroissance", " dB/s")
        self._toggle("rf_axis", "Axe RF ciel reconstituée")
        self._toggle("grid", "Grille")
        self._toggle("fill", "Remplissage")
        auto = self._toggle("auto_scale", "Centrer l’échelle automatiquement")
        baseline = self._number("base", "Ligne de base", " dB")
        baseline.setDisabled(auto.isChecked())
        auto.toggled.connect(baseline.setDisabled)
        self._number("db_div", "Échelle", " dB/div")
        self._toggle("show_threshold", "Tracer le seuil visuel")
        self._number("threshold", "Seuil", " dB")
        self.form = W.QFormLayout(waterfall)
        self.form.setContentsMargins(14, 14, 14, 14)
        from .clocks import MODES
        self._toggle("clock_visible", "Repères horaires sur cette vue")
        modes = W.QComboBox()
        for key, name in MODES.items():
            modes.addItem(name, key)
        modes.setCurrentIndex(modes.findData(profile.clock_mode))
        self.form.addRow("Heure des deux vues", modes)
        self.readers["clock_mode"] = modes.currentData
        self.readers["utc_axis"] = lambda: modes.currentData() == "utc"
        count = self._number("line_ffts", "FFT par ligne", "")
        count.setSpecialValueText("Selon la durée")
        seconds = self._number("seconds", "Durée par ligne", " s", 3)
        seconds.setSpecialValueText("Une FFT")
        seconds.setDisabled(bool(count.value()))
        count.valueChanged.connect(lambda value: seconds.setDisabled(bool(value)))
        self._number("history", "Historique", " lignes")
        self._choices("aggregation", "Agrégation", ["Moyenne", "Maximum"])
        self.palette = self._choices("palette", "Palette", [*PALETTES, "Personnalisée"])
        if histogram is not None:
            x, y = histogram
            chart = pg.PlotWidget(background="#071522")
            chart.setFixedHeight(92)
            chart.setMouseEnabled(x=False, y=False)
            chart.hideAxis("left")
            chart.getAxis("bottom").setTextPen("#b4cde1")
            chart.plot(x, y, stepMode="center", pen="#39d5e4",
                       fillLevel=0, brush="#134571")
            self.form.addRow(chart)
        self.editor = pg.GradientWidget(orientation="bottom")
        self.editor.setBackground("#102236")
        self.editor.item.tickPen = pg.mkPen("#b4cde1")
        self.editor.setToolTip("Cliquez dans le dégradé pour ajouter une teinte. Double-clic sur un repère pour la modifier.")
        self.form.addRow(self.editor)
        self._set_gradient(profile)
        self.palette.currentTextChanged.connect(self._choose_gradient)
        self.editor.sigGradientChangeFinished.connect(
            lambda: self.palette.setCurrentText("Personnalisée"))
        levels = self._toggle("auto_levels", "Niveaux automatiques")
        for key, label in (("floor", "Plancher"), ("ceiling", "Plafond")):
            field = self._number(key, label, " dBFS/Hz")
            field.setDisabled(levels.isChecked())
            levels.toggled.connect(field.setDisabled)
        self._number("contrast", "Contraste", " ×")
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
        buttons.button(W.QDialogButtonBox.Cancel).setText("Annuler")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _number(self, key, label, unit, decimals=2):
        value = getattr(self.profile, key)
        field = W.QSpinBox() if isinstance(LIMITS[key][0], int) else W.QDoubleSpinBox()
        if isinstance(field, W.QDoubleSpinBox):
            field.setDecimals(decimals)
        field.setRange(*LIMITS[key])
        field.setSuffix(unit)
        field.setValue(value)
        field.setToolTip(f"{label} · {LIMITS[key][0]} à {LIMITS[key][1]}{unit} · affichage seul")
        self.form.addRow(label, field)
        self.readers[key] = field.value
        return field

    def _toggle(self, key, label):
        field = W.QCheckBox(label)
        field.setChecked(getattr(self.profile, key))
        self.form.addRow(field)
        self.readers[key] = field.isChecked
        return field

    def _choices(self, key, label, choices):
        field = W.QComboBox()
        field.addItems(choices)
        field.setCurrentText(getattr(self.profile, key))
        self.form.addRow(label, field)
        self.readers[key] = field.currentText
        return field

    def _use_color(self, color):
        self.color.setText(color)
        swatch = G.QPixmap(26, 12)
        swatch.fill(G.QColor(color))
        self.color.setIconSize(swatch.size())
        self.color.setIcon(G.QIcon(swatch))

    def _select_color(self):
        color = W.QColorDialog.getColor(G.QColor(self.color.text()), self)
        if color.isValid():
            self._use_color(color.name())

    def _set_gradient(self, profile):
        with C.QSignalBlocker(self.editor.item):
            self.editor.restoreState({"mode": "rgb", "ticks": [
                (p, G.QColor(color).getRgb()) for p, color in profile.gradient()]})
        self.editor.item.updateGradient()

    def _choose_gradient(self, name):
        if name in PALETTES:
            self._set_gradient(replace(self.profile, palette=name))

    def accept(self):
        options = {key: reader() for key, reader in self.readers.items()}
        options["ticks"] = [(x, G.QColor(*rgba).name()) for x, rgba in self.editor.saveState()["ticks"]]
        try:
            self.profile = self.profile.update(dict(options, color=self.color.text()))
        except ValueError as exc:
            W.QMessageBox.warning(self, "Affichage", str(exc))
            return
        super().accept()
