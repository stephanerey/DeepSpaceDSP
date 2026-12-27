"""PS01. Import already-apparent site predictions. No observatory is inferred."""
from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from .filterbank import Series
from .pulsar import Model, _number


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Clé JSON dupliquée · {key}")
        result[key] = value
    return result


def _text(value, label):
    if (not isinstance(value, str) or not value.strip() or value != value.strip()
            or value.casefold() in {"?", "unknown", "inconnu", "inconnue", "null", "none"}):
        raise ValueError(f"{label} requis")
    return value


def load_catalog(path) -> dict[str, Model]:
    """Strict, versioned JSON. Each name designates one site and validity domain."""
    raw = Path(path).read_bytes()
    catalog = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    if (not isinstance(catalog, dict) or set(catalog) != {"schema", "entries"}
            or catalog["schema"] != "pulsar/1.0"
            or not isinstance(catalog["entries"], list) or not catalog["entries"]):
        raise ValueError("Catalogue pulsar/1.0 absent, vide ou incompatible")
    fields = {"name", "site", "provenance", "synthetic", "frame", "time_scale", "epoch_mjd",
              "ra_deg", "dec_deg", "period_s", "pdot", "dm", "valid_mjd",
              "phase0", "phase_reference_mhz"}
    models, names = {}, set()
    digest = sha256(raw).hexdigest()
    for entry in catalog["entries"]:
        if not isinstance(entry, dict) or set(entry) != fields:
            raise ValueError("Champs du modèle incomplets ou non reconnus")
        if entry["frame"] != "topocentric":
            raise ValueError("Fournir la période apparente au site, conversion barycentrique absente")
        if entry["time_scale"] != "UTC":
            raise ValueError("MJD à l’échelle UTC requis")
        name = _text(entry["name"], "Nom du pulsar")
        if name.casefold() in names:
            raise ValueError(f"Prédiction en double · {name}")
        names.add(name.casefold())
        ra, dec = entry["ra_deg"], entry["dec_deg"]
        if not (_number(ra) and _number(dec) and 0 <= ra < 360 and -90 <= dec <= 90):
            raise ValueError("Coordonnées ICRS en degrés invalides")
        if entry["phase_reference_mhz"] is None:
            raise ValueError("Fréquence de référence de la phase requise")
        models[name] = Model(name=name, site=_text(entry["site"], "Identifiant de station"),
                             position=f"ICRS {ra}° {dec:+}°", frame=entry["frame"],
                             provenance=_text(entry["provenance"], "Origine du modèle"),
                             synthetic=entry["synthetic"], catalog_sha256=digest,
                             epoch_mjd=entry["epoch_mjd"], valid_mjd=entry["valid_mjd"],
                             period_s=entry["period_s"], pdot=entry["pdot"], dm=entry["dm"],
                             phase0=entry["phase0"], phase_reference_mhz=entry["phase_reference_mhz"])
    return models


def prepare(series: Series, model: Model, *, site=None, utc_confirmed=False):
    """Check time, station and phase provenance, returning (series, model, report)."""
    if not isinstance(model, Model):
        raise ValueError("Prédiction de phase absente")
    if type(utc_confirmed) is not bool:
        raise ValueError("Confirmation UTC explicite requise")
    info = asdict(model)
    if model.frame == "relative":
        model.delay_s(series)
        first = float(model.rotations(series.start_s))
        info.update(phase="relative", first_phase=first % 1.,
                    apparent_period_s=float(model.period_at(series.start_s)),
                    qualification="Phase relative · période apparente déclarée, origine en temps relatif")
        return series, model, info

    recorded = series.meta.get("site")
    if site is not None:
        _text(site, "Identifiant de station")
    if recorded is not None and site is not None and site != recorded:
        raise ValueError("Conflit entre le site déclaré et le site enregistré")
    observed = _text(recorded if recorded is not None else site, "Site d’observation")
    if model.site != observed:
        raise ValueError("Prédiction établie pour un autre site")
    if series.mjd is None:
        raise ValueError("MJD UTC du premier centre absent, repliement relatif uniquement")
    domain = series.meta.get("time_domain")
    meta = dict(series.meta, site=observed)
    if domain != "utc_qualified":
        if not utc_confirmed or domain not in ("file_utc", None):
            raise ValueError("MJD UTC du premier centre non qualifié")
        meta.update(time_domain="utc_qualified", previous_time_domain=domain,
                    utc_confirmation="operator")
    if recorded is None:
        meta["site_confirmation"] = "operator"
    if recorded is None or domain != "utc_qualified":
        series = replace(series, meta=meta)
    delta = model.delay_s(series)
    args = dict(mjd=series.mjd, site=observed)
    t = np.array([0., (len(series.power)-1)*series.dt_s])-delta
    start, end = model.rotations(t, **args)
    period, last_period = model.period_at(t, **args)
    sigma = meta.get("uncertainty_s")
    clock = "incertitude UTC inconnue" if sigma is None else f"incertitude UTC {sigma:g} s"
    label = "Simulation · " if model.synthetic else ""
    info.update(phase="topocentric", time_scale="UTC", site_origin=meta.get("site_confirmation", "data"),
                utc_origin=meta.get("utc_confirmation", "data"), first_mjd=float(series.mjd),
                first_phase=float(start % 1.), last_phase=float(end % 1.),
                apparent_period_s=float(period), last_period_s=float(last_period),
                reference_mhz=float(series.frequency_mhz.max()), phase_delay_s=delta,
                utc_uncertainty_s=sigma, mjd_resolution_s=float(np.spacing(float(series.mjd))*86400.),
                timing_error_turns=None if sigma is None else float(sigma/min(period, last_period)),
                qualification=(f"{label}{model.name} · {observed} · phase topocentrique prédite "
                               f"{start % 1.:.6f} tour au premier centre · {clock}"))
    return series, model, info
