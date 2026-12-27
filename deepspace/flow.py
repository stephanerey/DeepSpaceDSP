"""Diagnostic ponctuel sur un extrait contigu de A, avant correction et décimation."""
from math import ceil, floor, log10

import numpy as np
from scipy.fft import fft

from .model import Frame


def _number(value, digits=2):
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")


def _level(power, unit="dBFS"):
    return _number(10*log10(power))+" "+unit if power > 0 else "puissance nulle"


def _zero_counts(iq):
    # Le dernier indice non nul évite de couper une suite à la frontière des blocs.
    count = longest = 0
    previous = -1
    for start in range(0,len(iq),65536):
        block = iq[start:start+65536]
        active = np.flatnonzero(block)
        count += len(block)-len(active)
        if active.size:
            longest = max(longest, start+int(active[0])-previous-1)
            if active.size > 1:
                longest = max(longest, int(np.diff(active).max())-1)
            previous = start+int(active[-1])
    return count, max(longest,len(iq)-previous-1)


def _time_report(frame):
    width = max(1, round(frame.fs/1000))
    n = frame.count//width
    if not n:
        return ["Extrait trop court pour une fenêtre de 1 ms."]
    blocks = frame.iq[:n*width].reshape(n,width)
    power = np.empty(n)
    step = max(1,262144//width)
    for i in range(0,n,step):
        x = blocks[i:i+step]
        power[i:i+step] = np.mean(np.square(np.abs(x),dtype=float),axis=1)
    dt = width/frame.fs
    median = float(np.median(power))
    minimum = float(power.min())
    pos = int(power.argmin())
    def timestamp(index):
        return "t "+_number(frame.t0+(index+.5)*dt,6)+" s"
    lines = [f"Puissance sur {_number(dt*1000,3)} ms · médiane {_level(median)} · "
             f"minimum {_level(minimum)} à {timestamp(pos)}"]
    if not median:
        return lines+["Médiane nulle, profondeur des creux indéterminée."]
    # Seuil descriptif. Une plage contiguë compte pour un seul creux.
    low = power <= median*10**(-2/10)
    edges = np.flatnonzero(np.diff(low,prepend=False,append=False)).reshape(-1,2)
    if not len(edges):
        return lines+["Aucun creux de 2 dB ou plus sous la médiane."]
    peaks = np.array([a+power[a:b].argmin() for a,b in edges])
    deepest = peaks[np.argsort(power[peaks],kind="stable")[:3]]
    def detail(index):
        depth = "nul" if not power[index] else _number(10*log10(power[index]/median))+" dB"
        return f"{timestamp(index)} ({depth})"
    lines.append(f"{len(peaks)} creux ≥ 2 dB · minima principaux · "+" · ".join(map(detail,deepest)))
    if len(peaks)>=4:
        gaps = np.diff(peaks)
        period = float(np.median(gaps))
        # Pas de fréquence inférée sur des creux isolés ou irréguliers.
        if period>=4 and np.max(np.abs(gaps-period))<=max(1.,.03*period):
            lines.append(f"Espacement régulier sur {len(gaps)} intervalles · "
                         f"≈ {_number(period*dt*1000)} ms · {_number(1/(period*dt))} Hz")
    return lines


def _center_levels(frame):
    """Densité bilatérale. Même durée en A et en B pour comparer les spectres."""
    size = min(frame.count,max(1,round(frame.fs/2)))
    rbw = frame.fs/size
    available = (size-1)//2
    # Toutes les cases latérales du lobe principal de Hann sont exclues.
    low = max(2,ceil(100/rbw))
    high = min(available,floor(700/rbw))
    if high-low<2:
        low,high = 2,min(available,12)
    if high-low<2:
        return None
    indices = np.r_[0,low:high+1,-high:-low+1]
    n = frame.count//size
    power = np.zeros(len(indices))
    window = np.hanning(size+1)[:-1]
    samples = frame.iq[:n*size].reshape(n,size)
    for x in samples:
        bins = fft(x*window,overwrite_x=True)[indices]
        power += np.abs(bins)**2
    power /= n*frame.fs*np.sum(window**2)
    return float(power[0]),float(power[1:].mean()),low*rbw,high*rbw,n,rbw


def inspect_iq(frame: Frame) -> str:
    """Lire les paires A de l'extrait figé sans altérer la chaîne de réception."""
    if frame.stream in ("B","F") or frame.meta.get("stride",1)!=1:
        raise ValueError("Le diagnostic nécessite les IQ A avant décimation.")
    if not np.isfinite(frame.iq).all():
        raise ValueError("Diagnostic impossible, IQ A non finis.")
    count,longest = _zero_counts(frame.iq)
    lines = [
        f"IQ A · [{frame.first}, {frame.end}[ · {_number(frame.count/frame.fs,6)} s · "
        f"{_number(frame.fs,0)} éch/s",
        f"Paires I = Q = 0 · {count} · plus longue suite {longest} ({_number(longest*1000/frame.fs,4)} ms)",
        *_time_report(frame),
        "Temps relatifs à l’origine IQ, au centre de chaque fenêtre de puissance.",
    ]
    spectrum = _center_levels(frame)
    if spectrum is None:
        lines.append("Extrait trop court pour comparer le zéro aux fréquences voisines.")
    else:
        dc,side,lo,hi,n,rbw = spectrum
        delta = "indéterminé"
        if dc>0 and side>0:
            level = 10*log10(dc)-10*log10(side)
            delta = ("+" if level>=0 else "")+_number(level)+" dB"
        lines += [
            f"A avant correction · {n} FFT Hann disjointes · RBW {_number(rbw,3)} Hz",
            f"0 Hz · {_level(dc,'dBFS/Hz')} · fond moyen des deux côtés "
            f"({_number(lo)} à {_number(hi)} Hz) · {_level(side,'dBFS/Hz')} · écart {delta}",
        ]
    lines.append("Estimation limitée à cet extrait et sensible aux raies voisines. Un creux seul ne démontre ni perte IQ ni panne.")
    return "\n".join(lines)
