"""Diagnostic hors ligne du bord supérieur du bloc 8C dans une capture A.

    python -B -m tools.diagnose_8c DOSSIER_SESSION [--output nouveau_rapport.json]

Aucun accès au récepteur. Les indices publiés partent du début de l'extrait.
Aucun décodeur de services, aucun test de significativité ni étalonnage RF.
"""

import argparse
import json
from pathlib import Path

import numpy as np
from scipy import signal

from deepspace.appearance import Appearance
from deepspace.dsp import Config, Engine, FFT
from deepspace.model import Law, RF
from deepspace.storage import Reader
from deepspace.views import History

FS, FC = 2_000_000, 200_000_000
# Mode I, en unités de l'horloge déclarée. Ne jamais arrondir avant le cumul.
T = FS / 2_048_000
N, PERIOD = int(2048*T), int(196608*T)
NULL, GUARD, SYMBOL = 2656*T, 504*T, 2552*T
LEFT, RIGHT = (30, 120), (140, 230)  # kHz, bornes incluses


def db(v):
    return 10*np.log10(np.maximum(v, 1.e-30))


def step(psd):
    """Niveaux moyens linéaires des deux plateaux, puis écart en décibels."""
    def level(band):
        lo, hi = band
        return float(db(psd[N//2+lo:N//2+hi+1].mean()))

    left, right = level(LEFT), level(RIGHT)
    return left, right, right-left


def spectra(frames, x):
    """Mêmes fenêtres disjointes à partir du premier IQ pour les trois calculs."""
    engine = Engine(Config(Law(), 1000, FFT(N)))
    profile = Appearance(trace="Moyenne", aggregation="Moyenne", seconds=.1,
                         history=1+len(x)//(100*N))
    ui = History(profile)
    total = np.zeros(N)
    for frame in frames:
        for row in engine.process(frame)[0]:
            total += row.psd
            ui.push(row, profile, None, RF(FC), None, None)
    count = len(x)//N
    if ui.trace_count != count or sum(line.count for line in ui.rows) != count:
        raise ValueError("Nombre de fenêtres incohérent")
    # Calcul SciPy indépendant, par lots pour plafonner la mémoire temporaire.
    welch = np.zeros(N)
    for i in range(0, count, 128):
        chunk = x[i*N:min(i+128, count)*N].astype(np.complex128)
        f, p = signal.welch(chunk, fs=FS, window="hann", nperseg=N, noverlap=0,
                            detrend=False, return_onesided=False, scaling="density")
        welch += p*(len(chunk)//N)
    hz, psd = np.fft.fftshift(f), np.fft.fftshift(welch/count)
    if not np.allclose(hz, row.hz, rtol=0, atol=1e-8):
        raise ValueError("Axes Welch et Engine différents")
    levels = db(psd)
    before, after, contrast = step(psd)
    k = int(np.argmin(np.diff(levels)))
    rows = np.array([step(line.values)[2] for line in ui.rows])
    waterfall = sum(line.values*line.count for line in ui.rows)/count
    center = N//2-640
    adjacent = np.r_[psd[center-5:center], psd[center+1:center+6]]
    return dict(
        window="Hann périodique", fft=N, overlap=0, count=count,
        discarded_iq=len(x) % N, bin_hz=FS/N, enbw_hz=row.enbw,
        engine_welch_max_abs_db=float(max(abs(levels-db(total/count)))),
        trace_welch_max_abs_db=float(max(abs(levels-ui.trace("Moyenne")))),
        waterfall_welch_max_abs_db=float(max(abs(levels-db(waterfall)))),
        left_khz=LEFT, left_dbfs_hz=before, right_khz=RIGHT, right_dbfs_hz=after,
        right_minus_left_db=contrast, waterfall_interval_s=profile.seconds,
        waterfall_rows=len(rows), last_row_windows=ui.rows[-1].count,
        waterfall_step_min_median_max_db=[float(rows.min()), float(np.median(rows)), float(rows.max())],
        steepest_fall_khz=[k-N//2, k+1-N//2], steepest_fall_db=float(levels[k+1]-levels[k]),
        edge_dbfs_hz={str(i): float(levels[N//2+i]) for i in range(120, 141)},
        center_khz=-640, center_dbfs_hz=float(levels[center]),
        center_vs_5_bins_each_side_db=float(levels[center]-db(adjacent.mean())))


def ring_mean(x, width):
    """Moyenne glissante circulaire, indexée par le début de la fenêtre."""
    sums = np.r_[0, np.cumsum(np.r_[x, x[:width-1]])]
    return (sums[width:]-sums[:-width])/width


def cyclic_lines(product):
    """Raies du produit retardé. Le bourrage de zéros affine seulement la grille."""
    m = 128
    y = product[:len(product)//m*m].reshape(-1, m).mean(axis=1, dtype=complex)
    size = 1 << (len(y)*8-1).bit_length()
    amplitude = abs(np.fft.fft(y, size))
    f = np.fft.fftfreq(size, m/FS)
    lines = []
    for harmonic in (77, 154, 231):
        expected = harmonic*FS/PERIOD
        select = np.flatnonzero(abs(f-expected) < 5)
        k = select[np.argmax(amplitude[select])]
        median = np.median(amplitude[abs(f-expected) < 30])
        lines.append(dict(harmonic=harmonic, expected_hz=expected, observed_hz=float(f[k]),
                          vs_local_median_db=float(2*(db(amplitude[k])-db(median)))))
    return dict(averaging_iq=m, resolution_hz=FS/(m*len(y)), grid_hz=FS/(m*size),
                search_radius_hz=5, median_radius_hz=30, peaks=lines)


def folded(x, periods):
    size = periods*PERIOD
    p = (abs(x[:size].reshape(periods, PERIOD))**2).mean(axis=0, dtype=float)
    if p.mean() == 0:
        raise ValueError("Puissance nulle")
    product = x[:-N].conj()*x[N:]
    z = product[:size].reshape(periods, PERIOD).mean(axis=0, dtype=complex)
    return p, z/p.mean(), product


def bands(x, periods, start, starts):
    """FIR témoins de largeur identique. Le décalage temporel du FIR est compensé."""
    coeff = signal.firwin(161, 230_000, window="hamming", fs=FS)
    result = {}
    for center in (-370_000, 370_000):
        taps = coeff*np.exp(2j*np.pi*center*np.arange(-80, 81)/FS)
        y = signal.oaconvolve(x, taps.astype(np.complex64), mode="same")
        p, cp, product = folded(y, periods)
        del product
        result[str(center)] = dict(
            null_vs_mean_db=float(db(ring_mean(p, round(NULL))[start]/p.mean())),
            product_over_power=float(abs(cp.mean())),
            guard_product_over_power=float(abs(ring_mean(cp, round(GUARD))[starts].mean())))
        del y
    return dict(taps=161, window="Hamming", half_width_hz=230_000, by_center_hz=result)


def timing(raw):
    """Phase de trame apprise sur la première moitié uniquement, puis contrôlée."""
    x = raw-raw.mean(dtype=complex).astype(raw.dtype)
    periods = (len(x)-N)//PERIOD
    split = periods//2
    p, cp, product = folded(x, periods)
    lines = cyclic_lines(product)
    del product
    powers = abs(x[:periods*PERIOD].reshape(periods, PERIOD))**2

    def minimum(group):
        return int(ring_mean(group.mean(axis=0, dtype=float), round(NULL)).argmin())

    start, check = minimum(powers[:split]), minimum(powers[split:])
    null_pos = (start+np.arange(round(NULL))) % PERIOD
    null_db = db(powers[:, null_pos].mean(axis=1, dtype=float)/powers.mean(axis=1, dtype=float))
    del powers
    starts = np.rint(start+NULL+np.arange(76)*SYMBOL).astype(int) % PERIOD
    corr = ring_mean(cp, round(GUARD))
    guards, controls = corr[starts], corr[(starts+1200) % PERIOD]
    phase = float(np.angle(guards.mean()))
    offsets = np.arange(-500, 1490)
    profile = cp[(starts[:, None]+offsets) % PERIOD].mean(axis=0)
    profile = (profile*np.exp(-1j*phase)).real
    # Plage contiguë autour du milieu de la garde au-dessus de la demi-amplitude.
    profile = np.convolve(profile, np.ones(9)/9, mode="same")
    inside = profile > abs(guards.mean())/2
    mid = int(np.argmin(abs(offsets-GUARD/2)))
    lo, hi = np.flatnonzero(~inside[:mid]), np.flatnonzero(~inside[mid:])
    width = int(mid+hi[0]-lo[-1]-1) if inside[mid] and len(lo) and len(hi) else None

    # Recherche d'un symbole répétitif au début de la trame non nulle.
    v = x[:periods*PERIOD].reshape(periods, PERIOD)
    repeated = (v[:-1].conj()*v[1:]).mean(axis=0, dtype=complex)/p.mean()
    score = abs(ring_mean(repeated, round(SYMBOL))[starts])
    lag = {}
    power = (abs(x)**2).mean(dtype=float)
    for k in range(N-4, N+5):
        lag[str(k)] = float(abs((x[:-k].conj()*x[k:]).mean(dtype=complex))/power)
    return dict(
        sample_clock="Fréquence déclarée, horloge non étalonnée",
        normalization="IQ recentrés. Module du produit conjugué moyen divisé par la puissance moyenne.",
        lag_iq=lag, product_spectrum=lines,
        mode_i=dict(frame_iq=PERIOD, frame_ms=1000*PERIOD/FS, null_iq=NULL,
                    symbol_iq=SYMBOL, symbol_hz=FS/SYMBOL, symbols=76, guard_iq=GUARD,
                    useful_iq=N, subcarrier_spacing_hz=FS/N),
        periods=periods, training_periods=split, start_iq=start, validation_start_iq=check,
        null_vs_mean_db=float(db(p[null_pos].mean()/p.mean())),
        null_validation_vs_mean_db=float(db(np.mean(10**(null_db[split:]/10)))),
        null_min_max_db=[float(null_db.min()), float(null_db.max())],
        guard_abs_mean=float(abs(guards).mean()), guard_abs_min=float(abs(guards).min()),
        control_offset_iq=1200, control_abs_mean=float(abs(controls).mean()),
        guard_width_half_amplitude_iq=width, guard_phase_rad=phase,
        apparent_offset_mod_1khz_hz=phase*FS/(2*np.pi*N),
        frame_lag_first_symbol=float(score[0]), frame_lag_other_symbols_mean=float(score[1:].mean()),
        frame_lag_other_symbols_max=float(score[1:].max()), subbands=bands(x, periods, start, starts))


def analyze(frames):
    """Un flux A contigu de 200 MHz à 2 Méch/s, sans identifiant dans les résultats."""
    frames = list(frames)
    if not frames:
        raise ValueError("Aucun IQ A")
    first = frames[0]
    expected = first.first
    for frame in frames:
        if (frame.stream != "A" or frame.fs != FS or frame.center != FC
                or frame.meta.get("stride", 1) != 1):
            raise ValueError("Diagnostic réservé à A, 200 MHz et 2 Méch/s")
        if (frame.identity != first.identity or frame.first != expected
                or frame.origin != first.origin or frame.gain != first.gain
                or (frame is not first and frame.meta.get("discontinuity"))):
            raise ValueError("Capture discontinue ou changement de configuration")
        if not np.isfinite(frame.iq).all():
            raise ValueError("IQ non finis")
        expected = frame.end
    x = np.concatenate([frame.iq for frame in frames])
    if len(x) < 4*PERIOD+N:
        raise ValueError("Au moins quatre périodes et un retard utile nécessaires")
    if np.all(x == x[0]):
        raise ValueError("IQ constants")
    peak = float(max(abs(x.real).max(), abs(x.imag).max()))
    return dict(
        capture=dict(fs_hz=FS, center_hz=FC, iq=len(x), seconds=len(x)/FS,
                     adapter=first.source if first.source in ("SoapySDR", "simulation") else None,
                     format=first.meta.get("format") if first.meta.get("format") in ("CF32", "CI16") else None,
                     bandwidth_hz=first.meta.get("bandwidth_hz"), gain_db=first.gain,
                     agc=first.meta.get("agc"), simulated=(first.source == "simulation"
                           or bool((first.meta.get("quality") or {}).get("simulated"))),
                     rms=float(np.sqrt((abs(x)**2).mean(dtype=float))), peak_component=peak,
                     components_at_full_scale=int(np.sum(abs(x.real) >= 1)+np.sum(abs(x.imag) >= 1))),
        hypothesis=dict(block="8C", center_hz=199_360_000, upper_hz=200_128_000,
                        lower_hz=198_592_000, lower_in_capture=False),
        spectra=spectra(frames, x), timing=timing(x),
        limits="Diagnostic descriptif ciblé. Aucun décodage de service, d’émetteur ou de codec.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path)
    parser.add_argument("--output", type=Path, help="Nouveau fichier JSON hors de la session")
    args = parser.parse_args()
    reader = Reader(args.session)
    if args.output and (args.output.suffix.lower() != ".json"
                        or args.output.resolve().is_relative_to(reader.path)):
        parser.error("Le rapport JSON doit rester hors de la session")
    # Limiter le repliement en mémoire, même sur une nuit entière.
    first = next((int(p["source_start"]) for p in reader.parts if p["product"] == "A"), None)
    if first is None:
        parser.error("Une capture de la voie A est nécessaire")
    data = analyze(reader.frames("A", start=first, stop=first+3*FS))
    output = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    if args.output:
        with args.output.open("x", encoding="utf-8") as file:
            file.write(output+"\n")
    else:
        print(output)


if __name__ == "__main__":
    main()
