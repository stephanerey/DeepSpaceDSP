"""Spectre d'un cycle associé manuellement à des IQ de A. Aucun accès aux émetteurs."""

from hashlib import sha256
from math import hypot, isfinite

import numpy as np

from .axes import AxisContext
from .dsp import FFT
from .spectroscopy import _delay, _utc, echo


def _reference_status(tx, clock, start, end):
    """Le repère RX est un événement externe. Il n'est jamais inféré de DT ou du pic."""
    if not tx:
        return "Retard indisponible · aucune référence émise"
    if not all(isinstance(tx.get(k), str) and tx[k].strip()
               for k in ("waveform_id", "waveform", "timing_source")):
        return "Retard indisponible · forme d’onde ou source des dates manquante"
    if tx.get("clocks_aligned") is not True or tx.get("qualified") is not True:
        return "Retard indisponible · référence non qualifiée ou horloges non alignées"
    if start is None or end is None or clock.uncertainty is None:
        return "Retard indisponible · UTC des IQ ou incertitude de datation manquante"
    sigma = tx.get("instrumental_sigma_s")
    if type(sigma) not in (int, float) or not isfinite(sigma) or sigma < 0:
        return "Retard indisponible · incertitude instrumentale manquante ou invalide"
    try:
        dt, _ = _delay(tx)
        if dt is None or dt <= 0 or not start <= _utc(tx["rx_utc"]) < end:
            return "Retard indisponible · repère RX absent ou hors IQ utilisés"
    except (ValueError, OverflowError, TypeError):
        return "Retard indisponible · vérifier les deux dates UTC"
    return None


def measure_cycle(frame, record, *, fft_samples, center_hz, half_signal_hz, half_total_hz,
                  path="observed", sites=(), convention=None, predicted_hz=None,
                  use_disk_spread=False, tx_reference=None):
    """Mesurer la puissance de bande sur des FFT A disjointes au pas naturel."""
    if (frame.stream in ("F", "B") or frame.meta.get("stride", 1) != 1
            or frame.meta.get("injection") and not frame.meta.get("quality", {}).get("simulated")):
        raise ValueError("Associer exclusivement un extrait IQ de la voie A")
    if (type(fft_samples) is not int or not 16 <= fft_samples <= 2_000_000 or
            not np.isfinite([center_hz, half_signal_hz, half_total_hz]).all()
            or not 0 < half_signal_hz < half_total_hz):
        raise ValueError("FFT ou bandes de signal et de bruit incompatibles")
    if abs(center_hz)+half_total_hz > frame.fs/2:
        raise ValueError("La bande des témoins dépasse la bande de A")
    if use_disk_spread and path not in ("monostatic", "bistatic"):
        raise ValueError("La largeur lunaire de WSJT-X nécessite un trajet EME")
    spread = record["predicted_spread_hz"] if use_disk_spread else None
    if spread is not None and (spread <= 0 or spread/2 +
            abs((predicted_hz if predicted_hz is not None else center_hz)-center_hz) > half_signal_hz):
        raise ValueError("Élargir la bande pour couvrir le disque prédit")
    m = frame.count//fft_samples
    if not m:
        raise ValueError("Sélection inférieure à une FFT complète")
    count = m*fft_samples
    stop = frame.first+count
    clock = AxisContext.from_frame(frame)
    start_utc = clock.utc(frame.t0)
    end_utc = clock.utc(frame.t0 + count/frame.fs)
    cycle = _utc(record["utc"])
    if start_utc is not None and end_utc is not None:
        # Contrôle de vraisemblance d'un rattachement manuel à un cycle de 6 s.
        if (cycle - end_utc).total_seconds() > 6 or (start_utc - cycle).total_seconds() > 6:
            raise ValueError("Le cycle et la sélection IQ sont distants de plus de six secondes")
    reason = _reference_status(tx_reference, clock, start_utc, end_utc)
    fft = FFT(fft_samples, "boxcar")
    freq = fft.grid(frame.fs)[0]
    keep = abs(freq-center_hz) <= half_total_hz
    hz = freq[keep]
    samples = frame.iq[:count].reshape(m, fft_samples)
    mean = np.zeros(len(hz))
    chunk = max(1, 1_000_000//fft_samples)
    for i in range(0, m, chunk):
        span = samples[i:i+chunk]
        if not np.isfinite(span).all():
            raise ValueError("IQ non finis")
        mean += fft.power(span, frame.fs)[:, keep].sum(axis=0)/m
    result, net = echo(hz, mean, band=(center_hz-half_signal_hz, center_hz+half_signal_hz),
                       path=path, sites=sites, convention=convention, predicted_hz=predicted_hz,
                       predicted_spread_hz=spread, duration_s=count/frame.fs,
                       tx_reference=tx_reference if reason is None else None)
    if reason is None:
        result["delay_sigma_s"] = hypot(result["delay_sigma_s"], clock.uncertainty)
    inside = (hz >= center_hz-half_signal_hz) & (hz <= center_hz+half_signal_hz)
    band_noise = float((mean[inside]-net[inside]).sum()*result["bin_hz"])
    ref = dict(session=frame.session, segment=frame.segment, source=frame.source, stream=frame.stream,
               epoch=str(frame.epoch), start=str(frame.first), stop=str(stop),
               utc_start=start_utc.isoformat() if start_utc else None,
               utc_end=end_utc.isoformat() if end_utc else None,
               uncertainty_s=clock.uncertainty, center_hz=frame.center, gain_db=frame.gain,
               fs_hz=frame.fs, count=count, discarded_samples=frame.count-count,
               association="manual", sha256=sha256(frame.iq[:count].astype("<c8", copy=False)).hexdigest())
    # Les conventions audio du journal ne modifient jamais l'axe du flux reçu.
    result.update(wsjt=dict(record, iq_reference=ref), unit="FS/Hz", integral_unit="FS",
                  band_noise=band_noise, power_with_noise=result["integral"]+band_noise,
                  fft_samples=fft_samples, half_total_hz=half_total_hz,
                  energy_unit="FS s", frequency_axis="A", fft_count=m,
                  delay_status=reason or "Différence de repères UTC externes qualifiés par l’opérateur",
                  tx_reference=tx_reference, clock_sigma_s=clock.uncertainty,
                  delay_uncertainty="RX clock and independent instrument, quadrature" if not reason else None,
                  agc=frame.meta.get("agc"), simulated=frame.meta.get("quality", {}).get(
                      "simulated", frame.source == "simulation"))
    return result, dict(frequency_a_hz=hz, psd_fs_hz=mean, net_fs_hz=net)
