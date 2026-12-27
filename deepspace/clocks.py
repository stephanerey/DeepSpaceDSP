"""Signal-time labels. PC reception time is never an observer clock."""
from datetime import timedelta, timezone

from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W

MODES = {"local": "Heure locale", "utc": "UTC", "relative": "Relatif"}


def local_date(instant, zone=None):
    """Ask Qt only for the historical offset. Keep Python's microseconds."""
    zone = zone or C.QTimeZone.systemTimeZone()
    if not zone.isValid():
        return None
    d = instant.astimezone(timezone.utc)
    q = C.QDateTime(C.QDate(d.year, d.month, d.day),
                    C.QTime(d.hour, d.minute, d.second, d.microsecond // 1000), C.Qt.UTC)
    if not q.isValid():
        return None
    try:
        return d.astimezone(timezone(timedelta(seconds=zone.offsetFromUtc(q))))
    except (OverflowError, ValueError):
        return None


def offset(date):
    seconds = int(date.utcoffset().total_seconds())
    hours, seconds = divmod(abs(seconds), 3600)
    return ("+" if date.utcoffset() >= timedelta(0) else "−") + f"{hours:02}" + (
        f":{seconds//60:02}" if seconds else "")


def moment(line, seconds, mode, live=False, zone=None):
    """Return a civil date and source. An unavailable date stays unavailable."""
    if line is None or line.context is None:
        return None, None
    date, source = line.utc(seconds), "UTC"
    if date is None and live and line.context.pc_origin is not None:
        try:
            date = line.context.pc_origin + timedelta(seconds=seconds)
            source = "PC ≈"
        except OverflowError:
            return None, None
    if mode == "local" and date:
        date = local_date(date, zone)
    return (date, source) if date else (None, None)


def time_label(line, mode, live=False, zone=None, digits=0, disambiguate=False):
    if line is None:
        return "×"
    date, _ = moment(line, line.mid, mode, live, zone)
    if mode == "relative" or not date:
        return ("t " + f"{line.mid:+.{digits}f} s").replace(".", ",")
    text = date.strftime("%H:%M:%S")
    if digits:
        text += "," + f"{date.microsecond:06}"[:digits]
    if disambiguate:
        text += " " + offset(date)
    return text


def details(line, mode, live=False, zone=None):
    def stamp(seconds):
        date, _ = moment(line, seconds, mode, live, zone)
        if date is None:
            return f"t {seconds:+.6f} s".replace(".", ",")
        return date.strftime("%Y-%m-%d %H:%M:%S,%f") + " UTC" + offset(date)

    _, source = moment(line, line.mid, mode, live, zone)
    caption = "Heure IQ inconnue"
    if source == "PC ≈":
        caption += " · PC ≈ réception indicative, incertitude inconnue"
    elif source:
        clock = line.context
        error = clock.uncertainty
        uncertainty = ("inconnue" if error is None else f"{error:.9f}".rstrip("0").rstrip(".").replace(".", ",")+" s")
        caption = "UTC qualifiée · " + (clock.method or "source IQ") + " · incertitude " + uncertainty
    return (f"{caption}\nMilieu {stamp(line.mid)} · t {line.mid:+.6f} s\n"
            f"De {stamp(line.t0)} à {stamp(line.t1)}\n"
            f"{line.count} FFT · segment {line.segment} · IQ [{line.start}, {line.stop}[")


def clock_icon(active):
    bitmap = G.QPixmap(48, 48)
    bitmap.fill(C.Qt.transparent)
    p = G.QPainter(bitmap)
    p.setRenderHint(G.QPainter.Antialiasing)
    p.setPen(G.QPen(G.QColor("#39d5e4" if active else "#bacfdc"), 3, cap=C.Qt.RoundCap))
    p.drawEllipse(6, 6, 36, 36)
    p.drawLine(24, 13, 24, 24)
    p.drawLine(24, 24, 32, 29)
    if not active:
        p.drawLine(5, 43, 43, 5)
    p.end()
    return G.QIcon(bitmap)


class ClockControl(W.QWidget):
    """Visibility belongs to one view. Reference selection is shared."""
    visibilityChanged = C.pyqtSignal(bool)
    modeChanged = C.pyqtSignal(str)

    def __init__(self, channel):
        super().__init__()
        box = W.QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.icon = W.QToolButton()
        self.icon.setObjectName("clockVisible" + channel)
        self.icon.setAccessibleName("Repères horaires " + channel)
        self.icon.setFixedSize(26, 24)
        self.icon.setCheckable(True)
        self.icon.clicked.connect(self.visibilityChanged)
        box.addWidget(self.icon)
        self.button = W.QToolButton()
        self.button.setObjectName("clockMode" + channel)
        self.button.setFixedSize(94, 24)
        self.button.setPopupMode(W.QToolButton.InstantPopup)
        self.menu = W.QMenu(self.button)
        self.actions = {}
        for key, name in MODES.items():
            action = self.menu.addAction(name)
            action.setCheckable(True)
            action.setObjectName("clock" + key.title() + channel)
            action.triggered.connect(lambda _, m=key: self.modeChanged.emit(m))
            self.actions[key] = action
        self.button.setMenu(self.menu)
        box.addWidget(self.button)
        self.icons = {state: clock_icon(state) for state in (True, False)}
        self.setStyleSheet("""
            QToolButton, QToolButton:checked {background:#0d3140; border:1px solid #236172;
                border-radius:3px; color:#50e2ed; font-size:12px; padding:0px;}
            QToolButton:hover, QToolButton:focus {border-color:#39d5e4;}
            QToolButton::menu-indicator {image:none;}
        """)

    def update_state(self, mode, visible, available):
        self.icon.setChecked(visible)
        self.icon.setIcon(self.icons[visible])
        self.icon.setToolTip(("Masquer" if visible else "Afficher") + " l’heure de cette vue")
        for key, action in self.actions.items():
            action.setChecked(key == mode)
        current = mode if available else "relative"
        self.button.setText((MODES[current] if visible else "Masqué") + "  ▾")
        self.button.setToolTip("Heure des deux vues · " + MODES[mode] + (
            "\nHeure IQ inconnue, affichage relatif." if current != mode else ""))
