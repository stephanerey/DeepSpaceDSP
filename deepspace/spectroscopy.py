"""M08/M09. Spectres bilatéraux linéaires de la voie A et journaux Echo de WSJT-X."""

from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import platform

import numpy as np

HI_REST = 1420405751.77
C_KMS = 299792.458


def _utc(text):
    if not isinstance(text, str):
        raise ValueError("Horodatage UTC requis")
    stamp = datetime.fromisoformat(text)
    if stamp.tzinfo is None or stamp.utcoffset().total_seconds() != 0:
        raise ValueError("Horodatage UTC requis")
    return stamp


def radio_velocity(hz, rest_hz=HI_REST, *, frame="topocentric", correction=None):
    """Vitesse radio en km/s. Une correction externe doit être datée et documentée."""
    f = np.asarray(hz, float)
    if not np.isfinite(rest_hz) or rest_hz <= 0 or np.any(f <= 0) or not np.isfinite(f).all():
        raise ValueError("La fréquence de ciel et celle de repos doivent être positives")
    velocity = C_KMS * ((rest_hz-f) / rest_hz)
    if frame == "topocentric" and correction is None:
        return velocity
    required = ("latitude_deg", "longitude_deg", "altitude_m", "ra_deg", "dec_deg",
                "coordinate_epoch", "utc", "method", "delta_radio_kms")
    if (frame not in ("barycentric", "LSRK") or not correction
            or correction.get("frame") != frame or any(k not in correction for k in required)
            or not correction["coordinate_epoch"] or not correction["method"]):
        raise ValueError("Changement de repère sans correction documentée ou déjà appliquée")
    _utc(correction["utc"])
    lat, lon, alt, ra, dec = (correction[k] for k in required[:5])
    delta = correction["delta_radio_kms"]
    if (not all(type(n) in (float, int) and np.isfinite(n) for n in (lat, lon, alt, ra, dec, delta))
            or abs(lat)>90 or abs(lon)>180 or not 0 <= ra < 360 or abs(dec)>90 or abs(delta)>=C_KMS):
        raise ValueError("Coordonnées ou correction de vitesse invalides")
    return velocity + delta


def _values(raw):
    return np.ma.asarray(raw, dtype=float).filled(np.nan)


def _valid(data, *masks):
    valid = np.isfinite(data) & (data >= 0)
    for mask in masks:
        if mask is not None:
            if np.shape(mask) != data.shape:
                raise ValueError("Masque de canaux incompatible")
            valid &= ~np.asarray(mask, dtype=bool)
    return valid


def _measure(hz, values, band):
    """Fond affine hors bande. Intégrale signée et largeur directe, sans modèle de raie."""
    f = np.asarray(hz, dtype=float)
    if f.ndim != 1 or len(f)<9 or not np.isfinite(f).all() or values.shape != f.shape:
        raise ValueError("Au moins neuf canaux sur une grille commune sont requis")
    step = (f[-1]-f[0])/(len(f)-1)
    if step == 0 or not np.allclose(np.diff(f), step, rtol=1e-8, atol=4*np.spacing(abs(f).max())):
        raise ValueError("Axe de fréquence non uniforme")
    df = abs(step)
    pivot = .5*(f[0]+f[-1])
    half = .5*abs(f[-1]-f[0])
    lo, hi = band if band is not None else (pivot-2*half/3, pivot+2*half/3)
    if not np.isfinite([lo, hi]).all() or lo >= hi:
        raise ValueError("Bande de mesure invalide")
    valid = np.isfinite(values)
    inside = (f >= lo) & (f <= hi)
    used = inside & valid
    side = ~inside & valid
    if not used.any() or min(np.sum(valid & (f < lo)), np.sum(valid & (f > hi))) < 2:
        raise ValueError("La bande de mesure doit conserver des témoins des deux côtés")
    design = np.column_stack((np.ones(len(f)), (f-pivot)/half))
    witness = design[side]
    gram = np.linalg.inv(witness.T @ witness)
    fit = gram @ (witness.T @ values[side])
    net = values - design @ fit
    scatter = float(np.sqrt(np.sum(net[side]**2)/(len(witness)-2)))

    def sigma(weights):
        # Covariance commune de l'intercept et de la pente estimés sur les témoins.
        v = weights @ design
        return float(scatter * np.sqrt(weights@weights + v@gram@v))

    k = int(np.argmax(np.where(used, net, -np.inf)))
    peak = float(net[k])
    unit = np.zeros(len(f))
    unit[k] = 1.

    def crossing(direction):
        j = k
        while 0 <= j+direction < len(f) and used[j+direction]:
            i, j = j, j+direction
            if net[j] <= peak/2:
                slope = net[j]-net[i]
                frac = (.5*peak-net[i])/slope
                w = .5*unit
                w[i] += frac-1
                w[j] -= frac
                return float(f[i]+frac*(f[j]-f[i])), w*((f[j]-f[i])/slope)
        return None  # Une lacune ne devient pas un flanc mesuré.

    left, right = (crossing(-1), crossing(1)) if peak > 0 else (None, None)
    width = width_sigma = center_sigma = None
    center = float(f[k]) if peak > 0 else None
    if left and right:
        width = abs(right[0]-left[0])
        center = (right[0]+left[0])/2
        width_sigma = sigma(right[1]-left[1])
        center_sigma = sigma((right[1]+left[1])/2)
    result = dict(peak=peak, peak_hz=float(f[k]), peak_sigma=sigma(unit), center_hz=center,
                  center_sigma_hz=center_sigma, width_hz=width, width_sigma_hz=width_sigma,
                  width_method="FWHM, linear crossings" if width else "unresolved",
                  integral=float(net[used].sum()*df), integral_sigma=sigma(used.astype(float)*df),
                  band_hz=[float(lo), float(hi)], bin_hz=df, useful_hz=float(used.sum()*df),
                  coverage=float(used.sum()/inside.sum()), excluded_count=int((~valid).sum()),
                  witness_bins=int(side.sum()), noise_psd=float(values[side].mean()),
                  background_at_pivot=float(fit[0]), pivot_hz=float(pivot),
                  background_per_hz=float(fit[1]/half), noise_sigma=scatter,
                  uncertainty="1 sigma, independent channels and affine baseline")
    return result, net


def hi_line(hz, on, off, *, band=None, mask=None, on_mask=None, off_mask=None,
            rest_hz=HI_REST, rest_source=None, frame="topocentric", correction=None,
            compatible=True):
    """Rapport relatif ON/OFF. True rejette un canal, y compris les OFF saturés ou pollués."""
    if not compatible:
        raise ValueError("ON et OFF incompatibles en bande ou en gain")
    if rest_hz != HI_REST and not rest_source:
        raise ValueError("Source de la fréquence de repos manquante")
    on, off = _values(on), _values(off)
    if on.shape != off.shape or on.shape != np.shape(hz):
        raise ValueError("Le spectre de référence doit utiliser les mêmes canaux")
    valid = _valid(on, mask, on_mask) & _valid(off, off_mask) & (off > 0)
    ratio = np.divide(on-off, off, out=np.full_like(on, np.nan), where=valid)
    radio_velocity(hz, rest_hz, frame=frame, correction=correction)
    result, net = _measure(hz, ratio, band)
    center = result["center_hz"]
    velocity = None if center is None else float(radio_velocity(center, rest_hz, frame=frame,
                                                               correction=correction))
    topo = None if center is None else float(radio_velocity(center, rest_hz))
    sigma = result["center_sigma_hz"]
    result.update(frame=frame, convention="radio", velocity_kms=velocity, topocentric_kms=topo,
                  velocity_sigma_kms=None if sigma is None else C_KMS*sigma/rest_hz,
                  correction=correction, rest_hz=rest_hz, rest_source=rest_source or "PRD 1.0 §16",
                  unit="relative ON/OFF", integral_unit="relative Hz",
                  bandpass="(ON-OFF)/OFF", noise_unit="relative ON/OFF")
    return result, net


def _delay(reference):
    if not reference or not reference.get("waveform_id") or reference.get("clocks_aligned") is not True:
        return None, None
    fields = ("tx_utc", "rx_utc", "instrumental_sigma_s")
    if any(reference.get(key) is None for key in fields):
        return None, None
    sigma = float(reference["instrumental_sigma_s"])
    dt = (_utc(reference["rx_utc"]) - _utc(reference["tx_utc"])).total_seconds()
    if not np.isfinite(sigma) or sigma < 0 or dt < 0:
        raise ValueError("Référence temporelle incohérente")
    return dt, sigma


def echo(hz, psd, *, band=None, mask=None, predicted_hz=None, predicted_spread_hz=None,
         path="observed", sites=(), convention=None, duration_s=None, tx_reference=None):
    """Intégrer la PSD sans supposer de largeur, de Doppler ni de synchronisation."""
    paths = {"observed": 0, "monostatic": 1, "bistatic": 2, "one_way": 2}
    if (path not in paths or len(sites) != paths[path] or not all(sites)
            or len(set(sites)) != len(sites) or path != "observed" and not convention):
        raise ValueError("Nommer les sites et la convention du trajet")
    if (predicted_hz is not None or predicted_spread_hz is not None) and path == "observed":
        raise ValueError("Une prédiction impose un modèle de trajet")
    if (predicted_hz is not None and not np.isfinite(predicted_hz)
            or predicted_spread_hz is not None and not 0 < predicted_spread_hz < np.inf
            or duration_s is not None and not 0 < duration_s < np.inf):
        raise ValueError("Prévision ou durée invalide")
    data = _values(psd)
    result, net = _measure(hz, np.where(_valid(data, mask), data, np.nan), band)
    center = result["center_hz"]
    residual = None if predicted_hz is None or center is None else center-predicted_hz
    delay, uncertainty = _delay(tx_reference)
    result.update(unit="relative/Hz", integral_unit="relative power", path=path,
                  sites=list(sites), doppler_convention=convention, predicted_hz=predicted_hz,
                  predicted_spread_hz=predicted_spread_hz, residual_hz=residual,
                  duration_s=duration_s, energy=None if duration_s is None else result["integral"]*duration_s,
                  energy_sigma=None if duration_s is None else result["integral_sigma"]*duration_s,
                  delay_s=delay, delay_sigma_s=uncertainty, tx_reference=tx_reference)
    return result, net


def _wsjt_rows(lines, utc_date, iq_reference):
    """Fenêtre Echo de WSJT-X, 10 colonnes ou 13 avec les diagnostics MFSK."""
    day = date.fromisoformat(utc_date)
    header = "UTC Hour Level Doppler Width N Q DF SNR dBerr".split()
    output = []
    for line_number, raw in enumerate(lines, start=1):
        fields = raw.split()
        if not fields or fields == header or fields == header+["DT", "TS", "EchoMsg"]:
            continue
        try:
            if len(fields) not in (10, 13) or len(fields[0]) != 6 or not fields[0].isdigit():
                raise ValueError
            stamp = datetime.strptime(fields[0], "%H%M%S").time()
            instant = datetime.combine(day, stamp, timezone.utc)
            hour, level, doppler, width, n, q, offset, snr, error = map(float, fields[1:10])
            seconds = stamp.hour*3600 + stamp.minute*60 + stamp.second
            if (not np.isfinite([hour, level, doppler, width, n, q, offset, snr, error]).all()
                    or not 0 <= hour <= 24 or width < 0 or not n.is_integer() or n < 1
                    or not 0 <= q <= 10 or error < 0 or abs(hour*3600-seconds) > 1):
                raise ValueError
            dt = spacing = message = None
            if len(fields) == 13:
                dt, spacing = map(float, fields[10:12])
                message = fields[12]
                if (not np.isfinite(dt) or not 0 < spacing < np.inf or len(message) > 6
                        or not message.isascii() or not message.isalnum()):
                    raise ValueError
            if output and instant.isoformat() <= output[-1]["utc"]:
                raise ValueError
        except ValueError as exc:
            raise ValueError(f"WSJT-X Echo • ligne {line_number} invalide ou hors date") from exc
        output.append(dict(utc=instant.isoformat(), hour=hour, level_db=level, line=line_number,
                           doppler_hz=doppler, predicted_spread_hz=width, cycles=int(n),
                           quality=q, offset_hz=offset, audio_peak_hz=1500.+offset,
                           snr_db=snr, snr_sigma_db=error, snr_reference_hz=2500,
                           diagnostic_dt_s=dt, tone_spacing_hz=spacing, echo_message=message,
                           layout="MFSK" if message else "Echo", audio_reference_hz=1500.,
                           doppler_convention="WSJT-X Echo, lunar disk center, DF relative to 1500 Hz",
                           iq_reference=iq_reference, delay_s=None, phase=None,
                           delay_status="Référence d’émission et horloges non établies par le journal"))
    if not output:
        raise ValueError("Journal Echo vide")
    return output


def import_wsjt(path, utc_date, *, iq_reference=None):
    """Lire des lignes de cycles sur une journée UTC déclarée par l'opérateur."""
    raw = Path(path).read_bytes()
    rows = _wsjt_rows(raw.decode("utf-8-sig").splitlines(), utc_date, iq_reference)
    digest = sha256(raw).hexdigest()
    for row in rows:
        row.update(source_file=Path(path).name, sha256=digest)
    return rows



def demo(seed=2026122611):
    """AC11 sans capture ni calibration absolue. Masques True exclus."""
    rng = np.random.default_rng(seed)
    hz = HI_REST + np.arange(-60000., 60001., 100.)
    target = HI_REST - 10000.
    line = .02*np.exp(-4*np.log(2)*((hz-target)/5000)**2)
    off = 1. + 2.5e-6*(hz-HI_REST)
    on = off*(1+line)
    bad = np.zeros(len(hz), dtype=bool)
    bad[[22, -30]] = True
    off[22] = 0.
    off[-30] = 20.
    hi_band = (target-18000, target+18000)
    hi, net = hi_line(hz, on, off, band=hi_band, off_mask=bad)
    on_n = on*(1.+rng.normal(0., .00015, len(hz)))
    off_n = off*(1.+rng.normal(0., .00015, len(hz)))
    noisy, net_n = hi_line(hz, on_n, off_n, band=hi_band, off_mask=bad)
    arrays = dict(hi_hz=hz, hi_velocity_kms=radio_velocity(hz), hi_on=on, hi_off=off,
                  hi_mask=bad, hi_line=net, hi_noisy=net_n, hi_noisy_on=on_n, hi_noisy_off=off_n,
                  hi_sigma=np.where(bad, np.nan, noisy["noise_sigma"]))
    report = dict(profile="PRD 1.0 AC11", provenance="simulation", seed=seed, numpy=np.__version__,
                  python=platform.python_version(), platform=platform.platform(), hi=hi, hi_noisy=noisy,
                  target_hz=target, rest_velocity_kms=float(radio_velocity(HI_REST)),
                  minus_10khz_kms=float(radio_velocity(target)),
                  hi_error_hz=abs(hi["center_hz"]-target), hi_tolerance_hz=hi["bin_hz"]/2)
    freq = np.arange(-150., 150.25, .5)
    arrays["echo_hz"] = freq
    for width in (10, 40):
        key = f"echo{width}"
        spread = width/np.sqrt(8*np.log(2))
        density = np.exp(-.5*(freq/spread)**2) / (np.sqrt(2*np.pi)*spread)
        measured = density + .002
        perturbed = measured + rng.normal(0, .00015, len(freq))
        kwargs = dict(band=(-100., 100.), path="monostatic", sites=("SIM-A",),
                      convention="two-way, residual from prediction", predicted_hz=0.,
                      duration_s=1.)
        ideal, net = echo(freq, measured, **kwargs)
        noisy, net_n = echo(freq, perturbed, **kwargs)
        arrays.update({key: net, key+"_noisy": net_n, key+"_psd": measured,
                       key+"_noisy_psd": perturbed, key+"_sigma": np.full_like(freq, noisy["noise_sigma"])})
        report.update({key: ideal, key+"_noisy": noisy})
    report["energy_error_relative"] = abs(report["echo10"]["energy"]/report["echo40"]["energy"]-1.)
    report["energy_tolerance_relative"] = .01
    report["passed"] = bool(report["energy_error_relative"] <= report["energy_tolerance_relative"]
                            and report["hi_error_hz"] <= report["hi_tolerance_hz"]
                            and report["rest_velocity_kms"] == 0.
                            and round(report["minus_10khz_kms"], 2) == 2.11
                            and report["echo10"]["delay_s"] is report["echo40"]["delay_s"] is None)
    return report, arrays


if __name__ == "__main__":
    root = Path("proof")
    root.mkdir(exist_ok=True)
    evidence, data = demo()
    archive = root/"ac11.npz"
    np.savez_compressed(archive, **data)
    evidence["npz_sha256"] = sha256(archive.read_bytes()).hexdigest()
    (root/"ac11.json").write_text(json.dumps(evidence, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    print("AC11", evidence["hi_error_hz"], "Hz", evidence["minus_10khz_kms"], "km/s",
          "relative energy error", evidence["energy_error_relative"])
    raise SystemExit(0 if evidence["passed"] else 1)
