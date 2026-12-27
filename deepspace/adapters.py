"""Entrées SDBU v2 et SoapySDR. Aucun périphérique ouvert lors de l'import."""

from collections import deque
from contextlib import ExitStack, contextmanager
import json
from math import isfinite
import socket
from struct import Struct
from threading import Lock
from time import monotonic, monotonic_ns
from uuid import uuid4

import numpy as np

from .model import Frame
from .radio import capabilities, compare, configure, measured, merged, read_state, update
from .telemetry import PointingHistory, json_message, pointing_frames

__all__ = ["BridgeClient", "decode_sdbu", "udp_frames", "soapy_devices",
           "soapy_capabilities", "soapy_frames", "pointing_frames", "PointingHistory"]

# Voir docs/work/SOURCES.md pour les révisions qualifiées sur vecteurs.
_HEADER = Struct(">4sBBHHBBIQQQQIIQII")
_DOMAINS = ("unknown", "device_relative", "host_monotonic", "unix_utc", "replay_relative")
_FORMATS = {1: "CS16", 2: "CF32"}
_LOCAL_RX = Lock()


@contextmanager
def _exclusive():
    if not _LOCAL_RX.acquire(blocking=False):
        raise RuntimeError("Récepteur ou Bridge déjà actif dans cette application")
    try:
        yield
    finally:
        _LOCAL_RX.release()


def _time(first, stamp, domain, method):
    return dict(sample_anchor=str(first), time_domain=domain, method=method,
                time_anchor_s=None if stamp is None else stamp / 1e9,
                timestamp_ns=None if stamp is None else str(stamp),
                host_rx_monotonic_ns=str(monotonic_ns()), uncertainty_s=None)


def decode_sdbu(raw, *, session="udp", generation=None, run_id=None, source="SDRBridge",
                expected_format=None, expected_stream=None):
    """Décoder un paquet entier. Les IQ non finis et les champs inconnus sont rejetés."""
    if not _HEADER.size <= len(raw) <= 65507:
        raise ValueError("Taille de datagramme SDBU invalide")
    (magic, version, fmt, flags, length, domain, reserved, stream, epoch, sequence,
     first, stamp, revision, rate, center, count, padding) = _HEADER.unpack_from(raw)
    if (magic != b"SDBU" or version != 2 or length != _HEADER.size or reserved or padding
            or flags & ~15 or not all((stream, revision, rate, count))
            or sequence+1 >= 2**64 or first+count >= 2**64):
        raise ValueError("En-tête SDBU v2 incohérent")
    if (domain >= len(_DOMAINS) or bool(flags & 1) != bool(domain)
            or not domain and (stamp or flags & 2)):
        raise ValueError("Horodatage SDBU incohérent")
    if expected_stream is not None and stream != expected_stream:
        raise ValueError("Flux distinct de l’abonnement")
    if fmt not in _FORMATS or expected_format and expected_format != _FORMATS[fmt]:
        raise ValueError("Format SDBU incompatible")
    if len(raw) != length + count * (4 if fmt == 1 else 8):
        raise ValueError("Taille de charge utile SDBU invalide")
    if fmt == 1:
        iq = np.frombuffer(raw, "<i2", offset=length).astype("<f4").view("<c8") / np.float32(32768)
    else:
        iq = np.frombuffer(raw, "<c8", offset=length)
        if not np.isfinite(iq).all():
            raise ValueError("Échantillon SDBU non fini")
    clock = _time(first, stamp if domain else None, _DOMAINS[domain],
                  "hardware" if flags & 2 else "SDBU" if domain else "unknown")
    meta = dict(format=_FORMATS[fmt], adapter_version="SDBU/2", generation=generation,
                flags=flags, sequence=sequence, rf_revision=revision, time=clock,
                server_run_id=run_id, discontinuity=bool(flags & 4),
                quality=dict(replay=bool(flags & 8), simulated=None,
                             continuity="discontinuity" if flags & 4 else "unknown"))
    return Frame(iq, first, rate, center, source=source, session=session, stream=str(stream),
                 epoch=epoch, segment=generation or "S1", meta=meta)


class BridgeClient:
    """API native TCP v1, liste fermée de commandes sans action RF."""

    def __init__(self, host="127.0.0.1", port=47632):
        self.address = (host, port)
        self.active = None

    def _request(self, method, **params):
        if method not in {"hello", "list_sources", "list_profiles", "subscribe",
                          "heartbeat", "unsubscribe", "goodbye"}:
            raise ValueError("Commande non autorisée")
        key = uuid4().hex
        request = dict(api_version=1, request_id=key, method=method, params=params)
        self.connection.sendall(json.dumps(request, allow_nan=False).encode() + b"\n")
        line = self.reader.readline(65537)
        if len(line) > 65536 or not line.endswith(b"\n"):
            raise ValueError("Réponse SDRBridge incomplète ou trop longue")
        response = json_message(line.decode("utf8"))
        if response.get("request_id") != key or response.get("ok") is not True:
            raise ValueError(f"Réponse SDRBridge refusée {response.get('error')}")
        return response["result"]

    def __enter__(self):
        self.connection = socket.create_connection(self.address, timeout=1.)
        self.reader = self.connection.makefile("rb")
        try:
            hello = self._request("hello", client_name="DeepSpaceDSP", client_version="1.0")
            if hello["role"] != "read":
                raise ValueError("Le rôle Bridge doit être read")
            self.run_id = hello["run_id"]
            self.period = float(hello["heartbeat_interval_s"])
            return self
        except BaseException:
            self._close()
            raise

    def discover(self):
        return self._request("list_sources")["items"], self._request("list_profiles")["items"]

    def subscribe(self, source_id, profile_id, profile_revision, port):
        if self.active is not None:
            raise ValueError("Abonnement déjà actif")
        self.active = self._request("subscribe", source_id=source_id, profile_id=profile_id,
                                    profile_revision=profile_revision, port=port, transport="udp_unicast")
        if (self.active["profile_id"] != profile_id
                or self.active["profile_revision"] != profile_revision):
            raise ValueError("Abonnement à un autre profil ou à une autre révision")
        return self.active

    def heartbeat(self):
        return self._request("heartbeat")

    def _close(self):
        self.reader.close()
        self.connection.close()

    def __exit__(self, kind, value, trace):
        try:
            if kind is None or kind is GeneratorExit:
                if self.active:
                    self._request("unsubscribe", subscription_id=self.active["subscription_id"])
                self._request("goodbye")
        finally:
            self._close()


def _warn(callback, message):
    if callback:
        callback(str(message))
    else:
        import warnings
        warnings.warn(str(message), RuntimeWarning, stacklevel=2)


def udp_frames(stop, host="127.0.0.1", port=7355, *, session="udp", on_error=None,
               subscription=None, expected_format=None):
    """Passif par défaut. L'abonnement est un dict source_id, profile_id, profile_revision."""
    with _exclusive(), ExitStack() as stack:
        udp = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        udp.bind((host, port))
        udp.settimeout(.1)
        generation = uuid4().hex
        profile = {}
        if subscription is not None:
            params = dict(subscription)
            client = stack.enter_context(BridgeClient(params.pop("host", "127.0.0.1"),
                                                      params.pop("port", 47632)))
            active = client.subscribe(**params, port=udp.getsockname()[1])
            fmt = {"ci16_le": "CS16", "cf32_le": "CF32"}.get(active["effective"]["sample_format"])
            if not fmt or expected_format and fmt != expected_format:
                raise ValueError("Format de profil inattendu")
            expected_format = fmt
            profile = dict(source=params["source_id"], run_id=client.run_id,
                           expected_stream=active["wire_stream_id"])
            due = monotonic() + client.period
        peer = current = None
        retired = deque(maxlen=256)
        last_boundary = None
        boundary_time = 0.
        while not stop.is_set():
            if subscription is not None and monotonic() >= due:
                client.heartbeat()
                due = monotonic() + client.period
            try:
                raw, sender = udp.recvfrom(65536)
            except TimeoutError:
                continue
            try:
                frame = decode_sdbu(raw, session=session, generation=generation,
                                    expected_format=expected_format, **profile)
                identity = (frame.stream, frame.epoch)
                start = frame.meta["sequence"] == 0 and frame.meta["discontinuity"]
                if current is not None and (identity != current or sender != peer):
                    if not start or identity in retired:
                        raise ValueError("Époque SDBU ancienne ou changement non signalé")
                    if identity != current:
                        retired.append(current)
                if frame.meta["discontinuity"]:
                    now = monotonic()
                    if raw == last_boundary and now-boundary_time <= .1:
                        # Le dédoublonnage par indice revient à Timeline.
                        frame.meta["discontinuity"] = False
                    else:
                        last_boundary, boundary_time = raw, now
                current, peer = identity, sender
                if subscription is not None:
                    frame.meta.update(profile_id=active["profile_id"],
                                      profile_revision=active["profile_revision"])
                yield frame
            except ValueError as error:
                _warn(on_error, error)


def _driver():
    try:
        import SoapySDR
    except (ImportError, OSError):
        from . import soapy_native as SoapySDR
        try:
            SoapySDR.library()
        except (RuntimeError, OSError, AttributeError) as exc:
            raise RuntimeError(f"SoapySDR indisponible pour ce Python · {exc}") from exc
    return SoapySDR


def soapy_devices():
    with _exclusive():
        return [dict(item) for item in _driver().Device.enumerate()]


@contextmanager
def _receiver(api, device):
    radio = api.Device(device)
    try:
        yield radio
    finally:
        # _exclusive reste détenu pendant unmake, sans attendre le GC.
        close = getattr(radio,"close",None)
        if callable(close):
            close()


def soapy_capabilities(device, channel=0):
    """Sondage explicite hors flux. Aucun réglage à la découverte."""
    with _exclusive():
        api = _driver()
        with _receiver(api,device) as radio:
            path = api.SOAPY_SDR_RX,channel
            caps = capabilities(radio,path)
            caps["effective"] = read_state(radio,path,caps)
            return caps


def _configure(radio, path, requested, on_error):
    caps = capabilities(radio,path)
    rejected = configure(radio,path,requested,caps)
    _, actual = measured(radio,path)
    compare(requested,actual,rejected)
    for label, reason in rejected.items():
        _warn(on_error,f"{label} indisponible • {reason}")
    return actual, rejected


def soapy_frames(stop, device="", channel=0, *, session="direct", settings=None,
                 on_error=None, link=None):
    """RX CF32. Une perte de taille inconnue ouvre une nouvelle époque locale."""
    with _exclusive(), ExitStack() as stack:
        if link is not None:
            stack.callback(link.close)
        api = _driver()
        radio = stack.enter_context(_receiver(api,device))
        path = (api.SOAPY_SDR_RX, channel)
        requested = dict(settings or {})
        # Un ancien profil peut demander Bias-T. Les options nécessitent toujours
        # une action explicite après ouverture, jamais l'application de défauts.
        for group in ("options","channel_options"):
            if requested.pop(group,None):
                _warn(on_error,"Options du pilote conservées hors ligne · appliquer manuellement")
        actual, rejected = _configure(radio,path,requested,on_error)
        stream = radio.setupStream(path[0], api.SOAPY_SDR_CF32, [channel])
        stack.callback(radio.closeStream,stream)
        if radio.activateStream(stream) != 0:
            raise RuntimeError("Ouverture RX refusée par le pilote")
        stack.callback(radio.deactivateStream,stream)
        epoch, first, gap = 1, 0, False
        revision, transition, pending = 0, None, None
        origin = 0
        if link is not None:
            caps, actual = measured(radio,path)
            link.bind(session)
            rounded = compare(requested,actual,rejected)
            link.publish(revision=0,requested=requested,effective=actual,capabilities=caps,
                         rejected=rejected,rounded=rounded,restart=False,changed=False,
                         first=first,epoch=epoch,error=" · ".join(rejected.values()))
        buffer = np.zeros(65536, np.complex64)
        generation = uuid4().hex
        while not stop.is_set():
            if link is not None and transition is None and (command := link.take(with_policy=True)):
                ack = update(radio,path,command[:2],caps,actual,epoch,first)
                caps = ack["capabilities"]
                if not ack["changed"]:
                    link.publish(**ack)
                    if ack.get("fatal"):
                        raise RuntimeError(ack["error"])
                else:
                    pending = ack
                    revision = ack["revision"]
                    previous,actual = actual,ack["effective"]
                    requested = merged(requested,ack["requested"])
                    rejected = ack["rejected"]
                    transition = dict(revision=revision,old=previous,new=actual,
                                      requested=ack["requested"],rejected=rejected,
                                      rounded=ack["rounded"],old_end=first,old_epoch=epoch,
                                      transient_iq=0,calibration=True)
                    if command[2] is not None:
                        transition["keep_sky"]=command[2]
                    if command[3]:
                        transition["auto_center"]=True
                    if previous["fs"] != actual["fs"]:
                        origin = first
            status = radio.readStream(stream, [buffer], len(buffer), timeoutUs=100000)
            if status.ret in (api.SOAPY_SDR_TIMEOUT, 0):
                continue
            if status.ret == api.SOAPY_SDR_OVERFLOW:
                _warn(on_error, "SoapySDR overflow • durée de perte inconnue")
                gap = True
                continue
            if not 0 < status.ret <= len(buffer):
                raise RuntimeError(f"Erreur RX {status.ret}")
            if gap:
                epoch += 1
                first = origin = 0
            if pending is not None and not transition["transient_iq"]:
                # Intervalle exclu explicite. Une durée de stabilisation physique
                # supérieure à cette lecture dépend du matériel et reste à qualifier.
                transition.update(transient_iq=int(status.ret),transient_first=first,
                                  transient_epoch=epoch,unknown_loss=gap)
                first += int(status.ret)
                gap = bool(status.flags & api.SOAPY_SDR_END_ABRUPT)
                continue
            if transition is not None:
                gap = transition["unknown_loss"] or gap
                transition.update(first=first,epoch=epoch,unknown_loss=gap)
                pending.update(first=first,epoch=epoch,transient_iq=transition["transient_iq"])
                link.publish(**pending)
                pending = None
            stamp = int(status.timeNs) if status.flags & api.SOAPY_SDR_HAS_TIME else None
            clock = _time(first, stamp, "device_relative" if stamp is not None else "unknown",
                          "driver" if stamp is not None else "unknown")
            meta = dict(adapter_version="SoapySDR/CF32", format="CF32", channel=channel,
                        time=clock, flags=int(status.flags), discontinuity=gap or transition is not None,
                        center_hz_requested=requested.get("center"), bandwidth_hz=actual["bandwidth"],
                        agc=actual["agc"], gains=actual["gains"], requested=requested,
                        effective=actual, rejected=rejected, generation=generation,
                        radio_revision=revision,rf_revision=revision,
                        quality=dict(continuity="unknown_loss" if gap else
                                     "calibration" if transition is not None else "continuous"))
            if transition is not None:
                meta["radio_transition"] = transition
                transition = None
            yield Frame(buffer[:status.ret], first, actual["fs"], actual["center"],
                        session=session, source="SoapySDR", epoch=epoch, segment=generation,
                        gain=actual["gain"], meta=meta, origin=origin)
            first += int(status.ret)
            gap = bool(status.flags & api.SOAPY_SDR_END_ABRUPT)
            if gap:
                _warn(on_error, "SoapySDR • fin de bloc abrupte")
