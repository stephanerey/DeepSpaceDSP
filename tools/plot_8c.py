"""Tracer la capture A de 200 MHz hors ligne avec python -B -m tools.plot_8c.

Le manifeste et les IQ originaux sont nécessaires. Aucun accès au matériel.
Les repères du bloc 8C sont nominaux. Le tracé n'identifie aucun émetteur.
"""
from pathlib import Path
import os

import numpy as np
from PyQt5 import QtCore as C, QtGui as G

from deepspace.appearance import app_icon
from deepspace.dsp import FFT
from deepspace.storage import Reader

ROOT = Path(__file__).resolve().parents[1]
SESSION = "20261227-145223-ae315f"
DIGEST = "f3777a46da06515314f129381ce04e1d590ed48a229da9582adb2c1c3237315f"
OUTPUT = ROOT / "proof" / "spectre_8c.png"
FS, FC, N = 2_000_000, 200_000_000, 2000
CENTER, EDGE = 199.360, 200.128  # MHz, repères nominaux
BANDS = ((30, 120), (140, 230))  # kHz, décalages par rapport à FC, bornes incluses


def measure():
    reader = Reader(ROOT / "sessions" / SESSION)
    part, = reader.parts
    frame = part["frame"]
    if (part["sha256"] != DIGEST or part["product"] != "A" or frame["quality"]["simulated"]
            or frame["fs_num"]/frame["fs_den"] != FS or frame["center_hz_effective"] != FC
            or reader.context["rf"] != dict(center=FC, chain=[], sigma=1, upstream=0)):
        raise ValueError("Le contenu ou les repères RF diffèrent de la capture attendue.")
    x = reader.extract(int(part["source_start"]), int(part["source_end_exclusive"]))

    # Welch bilatéral sans retrait de moyenne, par lots de 128 fenêtres.
    fft = FFT(N, window="hann", overlap=0)
    hz, _, _, enbw = fft.grid(FS)
    rows = x[:len(x)//N*N].reshape(-1, N)
    psd = np.zeros(N)
    for i in range(0, len(rows), 128):
        psd += fft.power(rows[i:i+128], FS).sum(axis=0)
    psd /= len(rows)
    means = [10*np.log10(psd[(lo*1000 <= hz) & (hz <= hi*1000)].mean())
             for lo, hi in BANDS]

    # Repliement indépendant en temps. Creux sur 1,296875 ms, arrondi au pas IQ.
    period, width = round(.096*FS), round(.001296875*FS)
    cycles = len(x)//period
    powers = (abs(x[:cycles*period].reshape(cycles, period))**2).mean(axis=0, dtype=float)
    total = np.r_[0, np.cumsum(np.r_[powers, powers[:width-1]])]
    dip = 10*np.log10((total[width:]-total[:-width]).min()/width/powers.mean())
    return ((FC+hz)/1e6, 10*np.log10(psd), means, len(x)/FS, len(rows), enbw, cycles, dip)


BG, PANEL, GRID = "#071522", "#0e2133", "#29465d"
WHITE, MUTED, TRACE = "#edf6fc", "#b4cde1", "#44dae7"
MINT, GOLD, BLUE = "#74e5b9", "#ffcc78", "#99bbff"
LEFT, RIGHT = 118, 1078


def fr(value, n=2):
    return f"{value:.{n}f}".replace(".", ",").replace("-", "−")


def render(p, mhz, levels, means, duration, count, enbw, cycles, dip):
    """Coordonnées en pixels logiques, positions de texte au milieu de la ligne."""
    def label(x, y, text, size=17, color=WHITE, bold=False, align="left"):
        font = G.QFont("Segoe UI")
        font.setPixelSize(size)
        font.setWeight(G.QFont.DemiBold if bold else G.QFont.Normal)
        p.setFont(font)
        p.setPen(G.QColor(color))
        fm = G.QFontMetricsF(font)
        shift = {"left": 0, "center": .5, "right": 1}[align]*fm.horizontalAdvance(text)
        p.drawText(C.QPointF(x-shift, y+(fm.ascent()-fm.descent())/2-1), text)

    def line(x1, y1, x2, y2, color=GRID, width=1, dashed=False):
        pen = G.QPen(G.QColor(color), width)
        if dashed:
            pen.setDashPattern([4, 3])
        p.setPen(pen)
        p.drawLine(C.QPointF(x1, y1), C.QPointF(x2, y2))

    def panel(top, title):
        p.setPen(G.QPen(G.QColor("#213b51"), 1))
        p.setBrush(G.QColor(PANEL))
        p.drawRoundedRect(C.QRectF(40, top, 1420, 306), 14, 14)
        line(1125, top+24, 1125, top+282)
        label(65, top+30, title, 23, WHITE, True)
        label(RIGHT, top+31, "Densité spectrale (dBFS/Hz)    ·    Fréquence RF (MHz)",
              17, MUTED, align="right")

    def plot(top, lo, hi, bottom, ceiling, xticks, yticks, zoom=False):
        def xpos(f):
            return LEFT + (RIGHT-LEFT)*(f-lo)/(hi-lo)

        def ypos(level):
            return top + (ceiling-level)*198/(ceiling-bottom)

        end = top+198
        p.fillRect(C.QRectF(LEFT, top, RIGHT-LEFT, 198), G.QColor("#081929"))
        for f in xticks:
            x = xpos(f)
            line(x, top, x, end)
            label(x, end+20, fr(f, 3), 16, MUTED, align="center")
        for level in yticks:
            y = ypos(level)
            line(LEFT, y, RIGHT, y)
            label(LEFT-15, y, fr(level, 0), 16, MUTED, align="right")
        if zoom:
            for (start, stop), color in zip(BANDS, (MINT, BLUE)):
                x1, x2 = xpos(200+start/1000), xpos(200+stop/1000)
                p.fillRect(C.QRectF(x1, top, x2-x1, 198), G.QColor("#16"+color[1:]))
                line(x1, top, x2, top, color, 3)
        else:
            p.fillRect(C.QRectF(xpos(200), top, xpos(200.25)-xpos(200), 198),
                       G.QColor("#14ffcc78"))
            for bound in (200, 200.25):
                line(xpos(bound), top, xpos(bound), end, "#897454")
        markers = [(EDGE, GOLD)] if zoom else [(CENTER, MINT), (EDGE, GOLD)]
        for f, color in markers:
            x = xpos(f)
            line(x, top, x, end if zoom else top+138, color, 1.6, True)
            if not zoom:
                line(x, top+172, x, end, color, 1.6, True)

        # Toutes les classes de fréquence de la zone, sans lissage graphique.
        p.save()
        p.setClipRect(C.QRectF(LEFT, top, RIGHT-LEFT, 198))
        select = (mhz >= lo) & (mhz <= hi)
        x, y = xpos(mhz[select]), ypos(levels[select])
        path = G.QPainterPath(C.QPointF(x[0], y[0]))
        for x_i, y_i in zip(x[1:], y[1:]):
            path.lineTo(x_i, y_i)
        area = G.QPainterPath(path)
        area.lineTo(x[-1], end)
        area.lineTo(x[0], end)
        grad = G.QLinearGradient(0, top, 0, end)
        grad.setColorAt(0, G.QColor("#3a39d5e4"))
        grad.setColorAt(1, G.QColor("#0339d5e4"))
        p.fillPath(area, G.QBrush(grad))
        p.strokePath(path, G.QPen(G.QColor(TRACE), 2 if zoom else 1.5,
                                   join=C.Qt.RoundJoin))
        p.restore()
        for f, color in markers:
            y = ypos(levels[np.argmin(abs(mhz-f))])
            p.setPen(G.QPen(G.QColor(color), 2.5))
            p.setBrush(G.QColor(BG))
            p.drawEllipse(C.QPointF(xpos(f), y), 4, 4)
            if zoom:
                label(xpos(f)+13, top+23, fr(f, 3)+" MHz", 17, color, True)
            else:
                label(xpos(f), top+155, fr(f, 3), 17, color, True, "center")

    p.drawPixmap(C.QRect(40, 23, 40, 40), app_icon().pixmap(128, 128))
    label(92, 42, "DeepSpaceDSP", 21, WHITE, True)
    label(254, 44, "VOIE A    /    CAPTURE IQ", 15, TRACE, True)
    label(40, 97, "Le bord supérieur du bloc 8C", 41, WHITE, True)
    for x, name, value in [(834, "Accord du SDR", "200,000 MHz"),
                           (1082, "Échantillonnage", "2 Méch/s"),
                           (1301, "Durée de capture", fr(duration, 5)+" s")]:
        line(x-34, 50, x-34, 108)
        label(x, 58, name, 17, MUTED)
        label(x, 93, value, 25, WHITE, True)

    panel(145, "Spectre de la bande reçue")
    plot(206, 199, 201, -112, -74, np.arange(199, 201.01, .25), range(-110, -79, 10))
    label(1156, 177, "Repères du bloc 8C", 21, WHITE, True)
    for y, name, value, color in [(225, "Centre nominal", CENTER, MINT),
                                  (306, "Bord supérieur nominal", EDGE, GOLD)]:
        line(1156, y, 1178, y, color, 2, True)
        label(1190, y, name, 17, MUTED)
        label(1190, y+31, fr(value, 3)+" MHz", 24, color, True)
    line(1156, 374, 1428, 374)
    label(1156, 400, "Zone agrandie en dessous", 16, MUTED)
    label(1156, 424, "200,000 à 200,250 MHz", 17, WHITE, True)

    panel(465, "Détail de la transition")
    plot(526, 200, 200.25, -86, -77, np.linspace(200, 200.25, 6), range(-86, -77, 2), True)
    label(1156, 497, "Moyennes par bande", 21, WHITE, True)
    for y, (a, b), level, color in zip((545, 621), BANDS, means, (MINT, BLUE)):
        line(1156, y, 1178, y, color, 3)
        label(1190, y, f"200,{a:03d} à 200,{b:03d} MHz", 17, MUTED)
        label(1190, y+31, fr(level)+" dBFS/Hz", 23, color, True)
    line(1156, 689, 1428, 689)
    label(1156, 725, "Baisse", 20, WHITE, True)
    label(1428, 725, fr(means[0]-means[1])+" dB", 29, GOLD, True, "right")

    label(42, 808, "Signature compatible avec le DAB en mode I", 21, MINT, True)
    label(501, 809, f"Repliement sur {cycles} périodes de 96 ms   ·   Minimum à {fr(-dip)} dB sous la moyenne", 17)
    label(1458, 809, "Sans décodage ni identification d’émetteur", 16, MUTED, align="right")
    line(41, 835, 1459, 835)
    n = f"{count:,}".replace(",", " ")
    label(42, 862, f"Welch   ·   {n} fenêtres de Hann disjointes de 2 000 points   ·   "
          f"Pas de 1 kHz   ·   ENBW de {fr(enbw/1000, 1)} kHz", 17, MUTED)
    label(1458, 862, "RF = 200,000 MHz + fréquence IQ", 17, WHITE, True, "right")


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if os.name == "nt":
        os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ["SystemRoot"])/"Fonts"))
    app = G.QGuiApplication.instance() or G.QGuiApplication([])
    image = G.QImage(3000, 1800, G.QImage.Format_ARGB32_Premultiplied)
    image.fill(G.QColor(BG))
    painter = G.QPainter(image)
    try:
        painter.setRenderHints(G.QPainter.Antialiasing | G.QPainter.TextAntialiasing)
        painter.scale(2, 2)
        render(painter, *measure())
    finally:
        painter.end()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    if not image.scaled(1500, 900, C.Qt.IgnoreAspectRatio, C.Qt.SmoothTransformation).save(str(OUTPUT)):
        raise OSError(OUTPUT)
    print(OUTPUT)


if __name__ == "__main__":
    main()
