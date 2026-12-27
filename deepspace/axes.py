"""Per-window source coordinates, independent of the GUI and of queued delivery."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math

from .model import Frame, Law, index


@dataclass(frozen=True)
class AxisContext:
    epoch: int
    origin: int
    center: float | None
    clock_revision: object
    utc_origin: datetime | None
    uncertainty: float | None
    law: Law | None = None
    pc_origin: datetime | None = None
    method: str | None = None

    @classmethod
    def from_frame(cls, frame: Frame, stride=1, law=None):
        clock = frame.meta.get("time") or {}
        if not isinstance(clock, dict):
            clock = {}
        # A B sample count is decimated but its absolute anchor uses source IQ.
        center = frame.meta.get("input_center_hz") if frame.stream == "B" else frame.center
        anchor = error = None
        if clock.get("time_domain") == "utc_qualified":
            try:
                instant = datetime.fromisoformat(clock["utc"])
                sample = clock["sample_anchor"]
                sample = sample if type(sample) is int and sample >= 0 else index(sample)
                elapsed = (sample - frame.origin) / (frame.fs * stride)
                if instant.utcoffset() is not None:
                    uncertainty = clock.get("uncertainty_s")
                    if uncertainty is not None:
                        if not math.isfinite(uncertainty) or uncertainty < 0:
                            raise ValueError("Incertitude UTC invalide")
                        error = uncertainty
                    anchor = instant.astimezone(timezone.utc) - timedelta(seconds=elapsed)
            except (TypeError, KeyError, ValueError, OverflowError):
                # The IQ interval stays available even if its UTC is malformed.
                anchor = error = None
        # A PC receive timestamp is a display hint only. No fallback in utc().
        pc = None
        sample = frame.meta.get("pc_anchor")
        if type(sample) is int and sample >= 0:
            try:
                instant = datetime.fromisoformat(frame.meta["pc_rx_utc"])
                if instant.utcoffset() is not None:
                    elapsed = (sample - frame.origin) / (frame.fs * stride)
                    pc = instant.astimezone(timezone.utc) - timedelta(seconds=elapsed)
            except (TypeError, KeyError, ValueError, OverflowError):
                pass
        return cls(frame.epoch, frame.origin, center, clock.get("clock_revision"),
                   anchor, error, law, pc, clock.get("method"))

    def utc(self, seconds):
        if self.utc_origin is not None:
            try:
                return self.utc_origin + timedelta(seconds=seconds)
            except OverflowError:
                return None

    def clock_changed(self, previous):
        if (self.clock_revision != previous.clock_revision
                or (self.utc_origin is None) != (previous.utc_origin is None)):
            return True
        if self.utc_origin is None:
            return False
        tolerance = max(2.e-6, self.uncertainty or 0., previous.uncertainty or 0.)
        return abs((self.utc_origin - previous.utc_origin).total_seconds()) > tolerance
