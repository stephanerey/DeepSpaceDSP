"""Couplage facultatif du pointage aux sources de réception. Aucun appel de GUI."""

from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone
from threading import Event, Thread
from uuid import uuid4

from .adapters import soapy_frames, udp_frames
from .axes import AxisContext
from .model import Law, RF
from .telemetry import CatalogueEntry, PointingHistory, pointing_frames


def _clock_anchor(frame):
    utc = AxisContext.from_frame(frame).utc_origin
    return utc.timestamp() if utc is not None else None


def associate(frame, history, target, utc_error_s=None, *, cadence=.5):
    """Conserver le pointage brut même sans correspondance temporelle possible."""
    meta = dict(frame.meta)
    meta.pop("doppler_table", None)
    meta.pop("antrack", None)
    target = target or {}
    clock = meta.get("time", {})
    if (clock.get("time_domain") == "unix_utc" and utc_error_s is not None
            and clock.get("time_anchor_s") is not None and 0 <= utc_error_s < 86400):
        # Déclaration opérateur explicite, distincte du drapeau hardware du datagramme.
        iso = datetime.fromtimestamp(clock["time_anchor_s"], timezone.utc).isoformat()
        meta["time"] = dict(clock, utc=iso, time_domain="utc_qualified",
                            uncertainty_s=utc_error_s, qualification="operator")
    anchor = _clock_anchor(replace(frame, meta=meta))
    state = history.at(None if anchor is None else anchor + frame.t0, cadence, points=True)
    points = state.pop("points", ())
    # Une publication future déjà en cache n'est jamais associée à des IQ antérieurs.
    message = state["message"] if anchor is not None else history.latest()
    if message:
        meta["antrack"] = message
    matched = state.pop("message")
    if matched:
        state["session_id"] = matched["session_id"]
        state["sequence"] = matched["sequence"]
    if target:
        meta["target"] = target
    if state["factor"] is not None:
        if state["target"] not in (target.get("name"), *(target.get("aliases") or ())):
            state.update(factor=None, reason="Cible différente du catalogue")
        elif not target.get("hz"):
            state.update(factor=None, reason="Fréquence de référence indisponible")
        elif matched["stream"] == "simulation" and not meta.get("quality", {}).get(
                "simulated", frame.source == "simulation"):
            state.update(factor=None, reason="Pointage simulé sur source non simulée")
        else:
            if len(points) > 1:
                meta["doppler_table"] = points
    meta["quality"] = dict(meta.get("quality", {}), pointing=state)
    return replace(frame, meta=meta)


def pointing_law(frame, rf=None):
    """Loi figée sur les deux derniers points valides. Une relecture peut les exploiter."""
    if frame is None:
        raise ValueError("Aucun bloc IQ disponible")
    state = frame.meta.get("quality", {}).get("pointing")
    if not state or not state.get("factor"):
        raise ValueError((state or {}).get("reason") or "Pointage non associé aux IQ")
    table = frame.meta.get("doppler_table")
    if not table:
        raise ValueError("Deux points Antrack consécutifs datés sont nécessaires")
    entry = CatalogueEntry(**frame.meta["target"])
    table = table[-2:]
    for stamp, _ in table:
        entry.value_at(stamp)
    return Law.utc(table, _clock_anchor(frame), rf=rf or RF(frame.center),
                   nominal=entry.hz, target=state["target"])


def pointing_summary(frame):
    msg = frame.meta.get("antrack")
    if not msg:
        return "Antrack • aucune publication"
    state = frame.meta.get("quality", {}).get("pointing") or {}
    target = msg["target"]
    quality = state.get("reason") or "valide"
    if state.get("stale") and state.get("age_s") is not None:
        quality = "âgé · " + quality
    age = state.get("age_s")
    age_txt = "—" if age is None else f"{age:.2f} s"
    return (f"Antrack {msg['stream']} • {target.get('name') or '—'} • "
            f"{age_txt} • {quality}")


def open_live(settings, stop, report, *, radio=None):
    """Lancement explicite seulement. Jamais de suivi d'aujourd'hui injecté dans un fichier."""
    session = uuid4().hex
    if settings["name"] == "SDRBridge":
        frames = udp_frames(stop, session=session, on_error=report, **settings["bridge"])
    elif settings["name"] == "SoapySDR":
        frames = soapy_frames(stop, session=session, on_error=report, link=radio, **settings["soapy"])
    else:
        raise ValueError("Mode de réception directe inconnu")
    config = settings.get("antrack", {})
    def frames_with_budget():
        for frame in frames:
            if settings.get("lo_error_hz"):
                frame = replace(frame, meta={**frame.meta, "lo_error_hz": settings["lo_error_hz"]})
            yield frame

    with closing(frames):
        if not config.get("enabled"):
            yield from frames_with_budget()
            return
        quit_pointing = Event()
        history = PointingHistory()

        def watch():
            for message in pointing_frames(quit_pointing, config["host"], config["port"], on_error=report):
                try:
                    history.add(message)
                except ValueError as error:
                    report(str(error))

        thread = Thread(target=watch, daemon=True, name="Pointing-v1")
        thread.start()
        previous = ""
        try:
            for frame in frames_with_budget():
                tagged = associate(frame, history, settings.get("target") or {}, config.get("utc_error_s"),
                                   cadence=config.get("cadence_s", .5))
                state = tagged.meta["quality"]["pointing"]
                status = (state.get("generation"), state["reason"], state["stale"])
                if status != previous:
                    report(pointing_summary(tagged))
                    previous = status
                yield tagged
        finally:
            quit_pointing.set()
            thread.join(1.25)
