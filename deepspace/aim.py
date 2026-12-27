"""Accord indicatif du SDR. Les calculs restent dans A, aucune commande RF."""

from math import isfinite


def _bounds(frame, cfg, slope, lo_error=0.):
    # La bande de sortie réservée inclut toute la transition du décimateur.
    bandwidth = frame.meta.get("bandwidth_hz")
    useful = min(frame.fs, bandwidth) if bandwidth and bandwidth > 0 else frame.fs
    transition = frame.fs / (2 * cfg.factor) if cfg.factor > 1 else 0.
    dt = (frame.meta.get("time") or {}).get("uncertainty_s")
    time_hz = None if dt is None else abs(slope) * abs(dt)
    error = (lo_error or 0.) + (time_hz or 0.)
    return useful, transition, time_hz, error


def instant_limit(frame, cfg):
    """Limite IQ au repos. Une trajectoire exige encore le contrôle complet."""
    useful, transition, _, error = _bounds(frame, cfg, 0., frame.meta.get("lo_error_hz"))
    return max(0., useful / 2 - transition - error)


def _envelope(law, start, stop):
    """Le maximum en valeur absolue d'une loi affine par morceaux est à un sommet."""
    if not law.table:
        return [(t, law.q + law.bias + t * law.slope) for t in (start, stop)], abs(law.slope)
    q0, q1 = law.evaluate([start, stop])[0]
    points = [(start, float(q0))]
    points.extend((t, q+law.bias) for t, q in law.table if start < t < stop)
    points.append((stop, float(q1)))
    slopes = (abs((q - p) / (t - s)) for (s, p), (t, q) in zip(law.table, law.table[1:])
              if s <= stop and t >= start)
    return points, max(slopes, default=0.)


def in_band(frame, cfg, law):
    """Contrôle local du canal effectivement utilisé, transition et datation comprises."""
    start, stop = frame.t0, (frame.end - 1 - frame.origin) / frame.fs
    if not law.valid(start) or not law.valid(stop):
        return False
    points, slope = _envelope(law, start, stop)
    useful, transition, _, error = _bounds(frame, cfg, slope, frame.meta.get("lo_error_hz", 0.))
    return max(abs(q) for _, q in points) + transition + error <= useful / 2


def tuning(frame, rf, cfg, horizon=60., lo_error=0., avoid_dc=0., law=None):
    """Accord centré, facultativement éloigné du zéro. Les durées sont en secondes."""
    if any(not isfinite(x) or x < 0 for x in (horizon, lo_error, avoid_dc)):
        raise ValueError("Durée et marges finies, positives ou nulles requises")
    law = law or cfg.law
    if law.source == "Antrack/continuous" and not law.table:
        raise ValueError("Suivi en attente de deux points datés")
    start = frame.t0
    historical = law.source == "Antrack/continuous" and start > law.table[-1][0]
    if historical:
        start = law.table[-1][0]
    if not law.valid(start):
        raise ValueError("Hors validité de la loi")
    stop = start + horizon
    if law.valid_until is not None:
        stop = min(stop, law.valid_until)
    if law.table:
        stop = min(stop, law.table[-1][0])
    points, slope = _envelope(law, start, stop)
    useful, transition, time_hz, error = _bounds(
        frame, cfg, slope, max(lo_error, frame.meta.get("lo_error_hz") or 0.))
    low = min(q for _, q in points)
    high = max(q for _, q in points)
    limit = useful / 2 - transition - error
    margin = limit - max(abs(low), abs(high))
    exit_s = None
    for (a, x), (b, y) in zip(points, points[1:]):
        if abs(x) > limit:
            exit_s = a - start
            break
        if abs(y) > limit:
            edge = limit if y > 0 else -limit
            exit_s = a - start + (b - a) * (edge - x) / (y - x)
            break
    half_span = (high - low) / 2
    centered = (high + low) / 2
    available = limit - half_span
    clearance = half_span + error + avoid_dc
    shift_dc = bool(avoid_dc and available >= clearance)
    if shift_dc:
        # Deux solutions symétriques. Privilégier la plus proche du centre actuel.
        centered += -clearance if centered >= 0 else clearance
    advice = None
    if rf.center is not None and available >= 0:
        advice = rf.center + rf.sigma * centered
    return dict(q_hz=points[0][1], envelope_hz=[low, high], margin_hz=margin,
                useful_hz=useful, transition_hz=transition, error_hz=error,
                time_hz=time_hz, time_bins=None if time_hz is None else
                time_hz * cfg.b.n * cfg.factor / frame.fs,
                advice_hz=advice, dc_shift=shift_dc, exit_s=exit_s, fits=available >= 0,
                covered_s=stop - start, at_s=start, historical=historical)


def prediction(frame, rf, cfg, horizon=60., lo_error=0., avoid_dc=0., law=None):
    """Résumé de bande permanent. Ne jamais présenter le dernier point comme une prévision."""
    try:
        v = tuning(frame, rf, cfg, horizon, lo_error, avoid_dc, law)
    except ValueError as exc:
        return str(exc)
    txt = f"q {v['q_hz']:+.2f} Hz · marge {v['margin_hz']:.1f} Hz"
    if v["historical"]:
        return f"Dernier point t {v['at_s']:.3f} s · {txt}"
    if v["exit_s"] is not None:
        warning = "hors bande" if v["exit_s"] == 0 else f"sortie dans {v['exit_s']:.1f} s"
        txt += " ⚠ " + warning
        if v["advice_hz"] is not None:
            txt += f" · accord conseillé {v['advice_hz']:.1f} Hz"
        elif not v["fits"]:
            txt += " · bande insuffisante"
    if v["covered_s"] < horizon:
        txt += f" · prévision limitée à {v['covered_s']:.2f} s"
    return txt
