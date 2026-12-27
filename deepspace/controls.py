"""M02. Observational safeguards and RF coordinates for descriptive controls."""
from dataclasses import asdict
import hashlib

import numpy as np


def iq_hash(frame):
    """Fingerprint the same normalised complex64 representation across input formats."""
    return hashlib.sha256(np.ascontiguousarray(frame.iq, dtype="<c8")).hexdigest()


def acquisition(frame):
    """Fields that must remain fixed between the selection and holdout."""
    return (frame.identity, frame.center, frame.gain, frame.meta.get("rf_revision"),
            frame.meta.get("conversion_revision"), frame.meta.get("bandwidth_hz"),
            frame.meta.get("polarization"), frame.meta.get("gains"), frame.meta.get("agc"))


def _direction(frame):
    target = frame.meta.get("target")
    if isinstance(target, dict):
        target = target.get("id") or target.get("name")
    if not isinstance(target, str) or not target.strip():
        return None
    if target.strip().casefold() in ("simulation", "direct", "fichier", "relecture", "unknown"):
        return None
    return target.strip()


def _chain(rf):
    return rf.center, tuple(map(tuple, rf.chain)), rf.sigma, rf.upstream


def off_selection(on, part, off, rf, off_rf):
    """Check acquisition provenance before using any OFF measurement."""
    if off.count < part.count:
        raise ValueError("Témoin OFF trop court pour la sélection ON")
    sample = off.slice(off.first, off.first+part.count)
    if on.center is None or sample.center != on.center or sample.fs != on.fs:
        raise ValueError("OFF incompatible avec le centre ou le débit de A")
    if sample.stream != on.stream or sample.source != on.source or sample.gain != on.gain:
        raise ValueError("OFF incompatible avec la source, la voie ou le gain")
    for field in ("channel", "bandwidth_hz", "polarization", "agc", "gains",
                  "rf_revision", "conversion_revision"):
        default = 0 if field == "channel" else None
        if sample.meta.get(field, default) != on.meta.get(field, default):
            raise ValueError(f"OFF incompatible avec le réglage {field}")
    if off_rf is not None and _chain(off_rf) != _chain(rf):
        raise ValueError("Chaîne de conversion OFF incompatible")
    if (sample.meta.get("stride", 1) != 1 or sample.meta.get("discontinuity")
            or not np.isfinite(sample.iq).all()):
        raise ValueError("Témoin OFF invalide ou discontinu")
    common = on.first < sample.end and sample.first < on.end
    if common and (sample.session == on.session or
                   any(on.meta.get(k) is not None and on.meta[k] == sample.meta.get(k)
                       for k in ("server_run_id", "acquisition_id", "recording_id", "seed"))):
        raise ValueError("Réemploi OFF d’un intervalle ON, d’une acquisition ou du même bruit")
    digest = iq_hash(sample)
    if (np.shares_memory(on.iq, sample.iq) or digest == iq_hash(part)
            or digest == iq_hash(on.slice(on.end-sample.count, on.end))):
        raise ValueError("Réemploi OFF des IQ de sélection ou de confirmation")
    target_on, target_off = _direction(on), _direction(sample)
    if target_on and target_off and target_on.casefold() == target_off.casefold():
        raise ValueError("Direction OFF identique à la direction ON")
    warnings = []
    if not (target_on and target_off):
        warnings.append("Direction ON ou OFF non documentée")
    if on.gain is None:
        warnings.append("Gain inconnu")
    if off_rf is None:
        warnings.append("Chaîne OFF non documentée")
    if on.meta.get("polarization") is None:
        warnings.append("Polarisation inconnue")
    info = dict(session_id=sample.session, source_id=sample.source, stream_id=sample.stream,
                segment_id=sample.segment, epoch=str(sample.epoch), origin=str(sample.origin),
                used=dict(source_start=str(sample.first), source_end_exclusive=str(sample.end)),
                source_rate=sample.fs, center_hz_effective=sample.center, gain_db=sample.gain,
                iq_sha256=digest, target_on=target_on, target_off=target_off,
                rf=asdict(off_rf) if off_rf is not None else None, limitations=warnings,
                comparison="Même temps écoulé et loi ON figée. Direction déclarée, pointage non vérifié.")
    return sample, info


def add_coordinates(data, report, rf, fixed_hz):
    """Return observed frequencies, and the independent fixed-DDC trace."""
    if rf.center is None:
        report.update(if_hz=None, if_span_hz=None, rf_span_hz=None)
        return
    for prefix, a in (("", data["raw_hz"]), ("fixed_", fixed_hz)):
        data[prefix+"if_hz"] = rf.center + rf.sigma*(a+rf.upstream)
        data[prefix+"rf_hz"] = rf.sky(a)
    report.update(if_hz=float(rf.center + rf.sigma*(report["f_A_hz"]+rf.upstream)),
                  if_span_hz=float(np.ptp(data["fixed_if_hz"])),
                  rf_span_hz=float(np.ptp(data["fixed_rf_hz"])))


def compare_levels(on, off, hz):
    """Heuristic for an OFF counterpart, never a false-alarm test or an identification."""
    center = len(hz)//2
    distance = np.abs(np.arange(len(hz))-center)
    side = off[distance > 3]
    floor = float(np.median(side)) if len(side) else None
    common = bool(floor is not None and floor > 0 and off[center] >= 20*floor)
    return dict(on_psd_at_fixed_hz=float(on[center]), psd_at_fixed_hz=float(off[center]),
                excess_psd_at_fixed_hz=float(on[center]-off[center]), median_off_psd=floor,
                counterpart=common if floor else None, global_p=None,
                criterion="Indice descriptif OFF au point figé ≥ 20 fois la médiane hors ±3 bins")
