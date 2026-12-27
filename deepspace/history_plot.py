"""DSN M03. Curves and station events use the same source IQ clock."""
from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime
import math

import numpy as np
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W
import pyqtgraph as pg

from .formats import utc_at
from .model import index
from .storage import Range


@dataclass(frozen=True)
class Event:
    start: int
    stop: int
    kind: str
    detail: str
    az: float | None = None
    el: float | None = None


@dataclass(frozen=True)
class History:
    origin: int
    fs: float
    span: Range
    events: tuple[Event, ...]
    refused: tuple[str, ...]

    def at(self, sample):
        # Subtract exact integers before converting an interval to seconds.
        return (sample - self.origin) / self.fs


def _finite(number):
    return type(number) in (float, int) and math.isfinite(number)


def _pointing(event, frame, sample, fs):
    state = event.get("state") or {}
    if state.get("reason") or state.get("stale"):
        return Event(sample, sample, "Suivi", state.get("reason") or "Pointage âgé")
    if event["type"] == "tracking_snapshot":
        # A recorded snapshot may contain the latest *unmatched* publication.
        # Only the saved association to this IQ block authorises using it.
        message = (event.get("snapshot") or {}).get("antrack") or {}
        clock = frame["time"]
        if (clock.get("time_domain") != "utc_qualified" or not clock.get("utc")
                or not message.get("session_id") or type(message.get("sequence")) is not int
                or any(state.get(k) != message[k] for k in ("session_id", "sequence"))
                or state.get("target") != (message.get("target") or {}).get("name")):
            raise ValueError("Association IQ et Antrack ambiguë")
        time = datetime.fromisoformat(utc_at(clock, sample, fs))
        published = datetime.fromisoformat(message["published_at"])
        if published.tzinfo is None or not 0 <= (time-published).total_seconds() <= 3.:
            raise ValueError("Pointage non daté, futur ou périmé")
        error = message.get("error") or {}
    else:
        # A manual journal can provide a direct IQ reference, without UTC.
        error = event.get("error") or {}
    az, el = error.get("az_deg"), error.get("el_deg")
    if not any(_finite(x) for x in (az, el)):
        raise ValueError("Erreur de pointage indisponible")
    if any(x is not None and not _finite(x) for x in (az, el)):
        raise ValueError("Erreur de pointage invalide")
    text = "  ·  ".join(f"{key} {x:+.5g}°" for key, x in (("Az", az), ("Él", el)) if x is not None)
    return Event(sample, sample, "Pointage", text, az, el)


def chronology(reader, report):
    """Match one time base. Never use wall-clock file or event creation times."""
    origin, fs = index(report["anchor"]), report["source_rate"]
    span = Range.parse(report["selection"])
    seg = report["segment_id"]
    if (not _finite(fs) or fs <= 0 or not seg or span.stride != 1
            or report.get("session_id", reader.session) != reader.session):
        raise ValueError("Origine, débit ou session IQ incompatible")
    examples = {s["segment_id"]: s["example_frame"] for s in reader.manifest["segments"]
                if "example_frame" in s}
    parts, epochs = [], set()
    for part in reader.parts:
        if part["product"] != "A":
            continue
        r = Range.parse(part)
        if r.stop <= span.start or r.start >= span.stop:
            continue
        h = part.get("frame") or examples.get(part["segment_id"])
        if not h:
            raise ValueError("Identité de partie IQ absente")
        epochs.add((part["segment_id"], h["epoch"]))
        if part["segment_id"] == seg:
            if (index(h.get("origin", h["time"]["sample_anchor"])) != origin
                    or h["fs_num"]/h["fs_den"] != fs or r.stride != 1
                    or parts and (r.start < parts[-1][0].stop or h["epoch"] != parts[0][1]["epoch"])):
                raise ValueError("Datation IQ ambiguë entre les parties")
            parts.append((r, h))
    if not parts or parts[0][0].start > span.start or parts[-1][0].stop < span.stop:
        raise ValueError("Intervalle hors des parties A enregistrées")
    epoch = parts[0][1]["epoch"]
    if report.get("epoch", epoch) != epoch:
        raise ValueError("Époque enregistrée incompatible")
    starts = [r.start for r, h in parts]
    events, refused = {}, []

    def put(event):
        if event.stop < event.start:
            raise ValueError("Intervalle de perte inversé")
        if span.start <= event.start < span.stop:
            events[event.start, event.stop, event.kind, event.detail] = event

    def gap(left, right):
        left, right = max(left, span.start), min(right, span.stop)
        if right > left:
            put(Event(left, right, "Perte", f"{right-left} paires IQ absentes"))

    for (prev, before), (cur, after) in zip(parts, parts[1:]):
        gap(prev.stop, cur.start)
        gain = after.get("gain_db")
        if _finite(gain) and gain != before.get("gain_db"):
            put(Event(cur.start, cur.start, "Gain", f"{gain:g} dB"))

    kinds = {"boundary": "Frontière", "retune": "Accord", "processing": "Traitement",
             "calibration": "Étalonnage", "tracking_status": "Suivi", "tracking": "Suivi",
             "unknown_loss": "Perte", "gain": "Gain", "gain_change": "Gain"}
    for e in reader.events:
        kind = e["type"]
        if (kind not in kinds and kind not in ("gap", "tracking_snapshot", "pointing")
                or e.get("product", "A") != "A" or e.get("segment_id", seg) != seg
                or e.get("epoch", epoch) != epoch):
            continue
        try:
            sample = index(e["sample"])
            left, right = sample, sample
            if kind in ("gap", "boundary"):
                left = index(e["expected"]) if "expected" in e else sample
                right = index(e["end"]) if e.get("end") is not None else sample
            if right < span.start or left >= span.stop:
                continue
            if len(epochs) > 1 and not e.get("segment_id"):
                raise ValueError("Époque ou segment ambigu")
            if right < left:
                raise ValueError("Rupture sans ordre temporel")
            if kind in ("gap", "boundary"):
                gap(left, right)
                if kind == "gap":
                    if left == right:
                        put(Event(sample, sample, "Perte", "Rupture de durée inconnue"))
                    continue
            if not span.start <= sample < span.stop:
                continue
            i = bisect_right(starts, sample)-1
            r, h = parts[i]
            if kind in ("tracking_snapshot", "pointing"):
                if not r.start <= sample < r.stop:
                    raise ValueError("Pointage dans une lacune IQ")
                put(_pointing(e, h, sample, fs))
                continue
            label = kinds[kind]
            value = e.get("gain_db")
            if kind == "boundary" and _finite(value) and i > 0 and value != parts[i-1][1].get("gain_db"):
                label = "Gain"
            detail = (f"{value:g} dB" if label == "Gain" and _finite(value)
                      else e.get("reason") or e.get("state") or label)
            put(Event(sample, sample, label, str(detail)))
        except (ValueError, KeyError, TypeError, OverflowError, AttributeError) as exc:
            refused.append(f"IQ {e.get('sample', '—')} · {exc}")
    return History(origin, fs, span, tuple(sorted(events.values(), key=lambda e: (e.start, e.kind))),
                   tuple(refused))


def integration_history(reader, job, result):
    """Rebuild the diagnostic from full and restored FFTs in the worker thread."""
    rows = job.rows
    first = next(reader.frames(block=1))
    report = dict(anchor=str(first.origin), source_rate=first.fs, segment_id=first.segment,
                  selection=Range(first.first, job.cursor).as_json())
    history = chronology(reader, report)
    if first.first < job.resumed_at < job.cursor:
        marker = Event(job.resumed_at, job.resumed_at, "Reprise", "Fin de l’état durable")
        history = History(history.origin, history.fs, history.span,
                          tuple(sorted((*history.events, marker), key=lambda e: e.start)), history.refused)
    pred = np.array([r.q for r in rows])
    peak = np.array([np.argmax(r.psd) for r in rows])
    residual = rows[0].hz[peak]
    noise = np.array([np.median(r.psd)/np.log(2.) for r in rows])
    data = dict(time_s=np.array([(r.t0+r.t1)/2 for r in rows]),
                raw_hz=pred+residual, prediction_hz=pred, residual_hz=residual,
                peak_psd=np.array([r.psd[i] for r, i in zip(rows, peak)]),
                zero_psd=np.array([r.psd[len(r.psd)//2] for r in rows]),
                noise_psd=noise, convergence_s=result.times, convergence=result.convergence)
    return history, data

_COLORS = {"Perte": "#ff9dad", "Gain": "#ffcc78", "Reprise": "#74e5b9",
           "Suivi": "#ccabff", "Pointage": "#ccabff"}


def _overlays(plot, history):
    for axis in ("left", "bottom"):
        plot.getAxis(axis).setTextPen("#b4cde1")
    # One graphics item per colour. Avoid one Qt object per update.
    groups = {}
    for event in history.events:
        if event.kind == "Pointage":
            continue
        colour = _COLORS.get(event.kind, "#92aeca")
        path = groups.setdefault(colour, G.QPainterPath())
        x0, x1 = history.at(event.start), history.at(event.stop)
        if x1 > x0:
            path.addRect(C.QRectF(x0, 0., x1-x0, 1.))
        else:
            path.moveTo(x0, 0.)
            path.lineTo(x0, 1.)
    vb = plot.getViewBox()
    for colour, path in groups.items():
        marks = W.QGraphicsPathItem(path)
        marks.setAcceptedMouseButtons(C.Qt.NoButton)
        marks.setPen(pg.mkPen(colour, width=1.5, style=C.Qt.DashLine))
        marks.setBrush(pg.mkBrush(*G.QColor(colour).getRgb()[:3], 40))
        marks.setZValue(-1)
        plot.addItem(marks, ignoreBounds=True)

        def scale(view, bounds, item=marks):
            item.setTransform(G.QTransform(1., 0., 0., bounds[1]-bounds[0], 0., bounds[0]))
        scale(vb, vb.viewRange()[1])
        vb.sigYRangeChanged.connect(scale)
    plot.setXRange(history.at(history.span.start), history.at(history.span.stop), padding=.01)


def _plot_series(plot, history, t, y, label, colour):
    t = np.asarray(t, float)
    if (y.shape != t.shape or t.ndim != 1 or not t.size or not np.isfinite(t).all()
            or np.any(np.diff(t) <= 0)
            or t[0] < np.nextafter(history.at(history.span.start), -np.inf)
            or t[-1] > np.nextafter(history.at(history.span.stop), np.inf)):
        raise ValueError("Axe temporel de la courbe incohérent")
    # Keep the actual data centres. A connector across a gap suggests a
    # measurement at a time for which we have no IQ.
    stops = [history.at(e.stop) for e in history.events if e.kind in ("Perte", "Frontière", "Accord")]
    cuts = np.unique(np.searchsorted(t, stops))
    cuts = cuts[(cuts > 0) & (cuts < len(t))]
    plot.plot(np.insert(t, cuts, np.nan), np.insert(y, cuts, np.nan), pen=colour, name=label,
              connect="finite", symbol="o" if len(t) <= 150 else None, symbolSize=4,
              symbolBrush=colour, symbolPen=None)


def _page():
    page = W.QWidget(objectName="history")
    page.setAttribute(C.Qt.WA_StyledBackground, True)
    page.setStyleSheet("QWidget#history, QTableView {background:#071522;color:#dceaf4}"
                       "QHeaderView::section {background:#17334c;color:#dceaf4;padding:4px}")
    return page


def _notice(text):
    label = W.QLabel(text)
    label.setStyleSheet("background:#071522;color:#ffcc78;padding:15px")
    return label


def _panel(history, make_plot, title, unit, t, curves, note=""):
    page = _page()
    form = W.QVBoxLayout(page)
    form.setContentsMargins(2, 2, 2, 2)
    plot = make_plot(title, ylabel=unit)
    form.addWidget(plot, 3)
    for (label, y), colour in zip(curves, ("#39d5e4", "#ffcc78", "#74e5b9", "#ccabff")):
        _plot_series(plot, history, t, np.asarray(y, float), label, colour)
    _overlays(plot, history)
    points = [e for e in history.events if e.kind == "Pointage"]
    if points:
        errors = make_plot("", ylabel="Erreur (°)")
        errors.setXLink(plot)
        plot.hideAxis("bottom")
        for p in (plot, errors):
            p.getAxis("left").setWidth(94)
        for key, name, colour in (("az", "Azimut", "#ccabff"), ("el", "Élévation", "#74e5b9")):
            pairs = [(history.at(e.start), getattr(e, key)) for e in points if getattr(e, key) is not None]
            if pairs:
                x, y = zip(*pairs)
                errors.plot(x, y, pen=None, symbol="o", symbolSize=5,
                            symbolPen=None, symbolBrush=colour, name=name)
        _overlays(errors, history)
        form.addWidget(errors, 2)
    legend = []
    for kind in sorted({e.kind for e in history.events if e.kind != "Pointage"}):
        legend.append(f'<span style="color:{_COLORS.get(kind, "#92aeca")}">┋ {kind}</span>')
    if not points:
        legend.append("Erreur de pointage indisponible")
    if history.refused:
        legend.append(f"{len(history.refused)} entrées écartées · voir Chronologie")
    if legend:
        form.addWidget(W.QLabel(" &nbsp; ".join(legend)))
    if note:
        text = W.QLabel(note)
        text.setWordWrap(True)
        form.addWidget(text)
    return page


class EventModel(C.QAbstractTableModel):
    headers = ("Temps (s)", "Indice IQ", "Fin exclue", "Type", "Détail")

    def __init__(self, history, parent):
        super().__init__(parent)
        self.history = history

    def rowCount(self, parent=C.QModelIndex()):
        return 0 if parent.isValid() else len(self.history.events)

    def columnCount(self, parent=C.QModelIndex()):
        return len(self.headers)

    def headerData(self, section, orientation, role):
        if role == C.Qt.DisplayRole and orientation == C.Qt.Horizontal:
            return self.headers[section]

    def data(self, idx, role):
        if idx.isValid() and role in (C.Qt.DisplayRole, C.Qt.ForegroundRole):
            event = self.history.events[idx.row()]
            if role == C.Qt.ForegroundRole:
                return G.QColor(_COLORS.get(event.kind, "#dceaf4"))
            return (f"{self.history.at(event.start):.9f}", str(event.start),
                    str(event.stop) if event.stop != event.start else "—",
                    event.kind, event.detail)[idx.column()]


def _event_page(history):
    page = _page()
    form = W.QVBoxLayout(page)
    form.addWidget(W.QLabel(f"Origine IQ {history.origin}   ·   {history.fs:g} éch/s   ·   "
                            f"{len(history.events)} événements enregistrés ou déduits des parties"))
    table = W.QTableView()
    table.setModel(EventModel(history, table))
    table.setSelectionBehavior(W.QAbstractItemView.SelectRows)
    table.verticalHeader().hide()
    table.resizeColumnsToContents()
    table.horizontalHeader().setStretchLastSection(True)
    form.addWidget(table)
    if history.refused:
        form.addWidget(W.QLabel("Associations écartées"))
        details = W.QPlainTextEdit("\n".join(history.refused))
        details.setReadOnly(True)
        details.setMaximumHeight(84)
        form.addWidget(details)
    return page


def _add_curves(tabs, history, data, plot, *, candidate):
    t = data["time_s"]
    tabs.addTab(_panel(history, plot, "Fréquence instantanée dans A", "Hz", t,
                       [("Maximum reconstruit", data["raw_hz"]), ("Modèle", data["prediction_hz"])]),
                "Trajectoire")
    tabs.addTab(_panel(history, plot, "Écart du maximum au modèle", "Hz", t,
                       [("Résidu", data["residual_hz"])]), "Résidu")
    if candidate:
        curves, refs = [], []
        for field, name in (("rf_hz", "RF"), ("if_hz", "FI")):
            values = data[field] if field in data else None
            if values is None or not np.isfinite(values).any():
                refs.append(name + " inconnue")
                continue
            reference = float(values[np.isfinite(values)][0])
            refs.append(f"{name} initiale {reference} Hz")
            curves.append((name + " corrigée", values - reference))
            fixed = "fixed_" + field
            if fixed in data and np.isfinite(data[fixed]).any():
                curves.append((name + " fixe", data[fixed] - reference))
        tab = (_panel(history, plot, "Écart aux fréquences initiales", "Hz", t, curves, "   ·   ".join(refs))
               if curves else _notice("   ·   ".join(refs)))
        tabs.addTab(tab, "RF et FI")
    noise = data["noise_psd"]
    tabs.addTab(_panel(history, plot, "Puissance spectrale par FFT", "FS/Hz", t,
                       [("Maximum", data["peak_psd"]), ("Bruit estimé", noise)]), "Niveaux")
    ratio = np.divide(data["peak_psd"], noise, where=noise > 0, out=np.full_like(t, np.nan))
    scores = [("Maximum / bruit", ratio)]
    if "zero_psd" in data:
        z = np.divide(data["zero_psd"], noise, where=noise > 0, out=np.full_like(t, np.nan)) - 1.
        scores.append(("Z local estimé à 0 Hz", z))
        note = ("Par FFT, Z local = P(0) / bruit estimé − 1. "
                "Bruit estimé par médiane / ln(2). Aucune probabilité globale de fausse alarme.")
    else:
        note = "Score au zéro indisponible sur cette ancienne fiche. Le maximum est descriptif."
    tabs.addTab(_panel(history, plot, "Contrôle local par FFT", "Rapport", t, scores, note), "Contrôle")
    tabs.addTab(_panel(history, plot, "Convergence au résidu zéro", "FS/Hz", data["convergence_s"],
                       [("Cumul pondéré", data["convergence"])]), "Convergence")
    tabs.addTab(_event_page(history), "Chronologie")


def add_history_tabs(tabs, reader, report, data, plot):
    try:
        history = chronology(reader, report)
    except (ValueError, KeyError, TypeError) as err:
        tabs.addTab(_notice(f"Superposition refusée · {err}"), "Trajectoire")
        return
    _add_curves(tabs, history, data, plot, candidate=True)


def add_integration_history(form, history, data, plot):
    tabs = W.QTabWidget()
    _add_curves(tabs, history, data, plot, candidate=False)
    tabs.setCurrentIndex(4)
    form.addWidget(tabs, 2)
