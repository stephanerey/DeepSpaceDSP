"""G12 signal time. All clocks and all samples are synthetic."""
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path

import numpy as np
from PyQt5 import QtCore as C, QtWidgets as W
import pytest

from deepspace.axes import AxisContext
from deepspace.clocks import details, local_date, moment, offset, time_label
from deepspace.dsp import Config, Engine, FFT, Spectrum
from deepspace.model import Frame
from deepspace.views import Scope


@pytest.fixture
def pair(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    if os.name == "nt":
        monkeypatch.setenv("QT_QPA_FONTDIR", str(Path(os.environ["SystemRoot"])/"Fonts"))
    app = W.QApplication.instance() or W.QApplication([])
    app.setStyle("Fusion")
    a, b = Scope("A"), Scope("B")
    for s in (a, b):
        s.zone = C.QTimeZone(b"Europe/Paris")
        assert s.zone.isValid()
        s.resize(635, 470)
        s.show()
    a.clockChanged.connect(b.set_clock)
    b.clockChanged.connect(a.set_clock)
    app.processEvents()
    yield a, b
    for s in (a, b):
        s.close()
        s.deleteLater()
    app.processEvents()


@pytest.mark.parametrize(("instant", "local", "zone"), [
    ("2026-12-27T16:11:37.012345", "2026-12-27T17:11:37.012345", "+01"),
    ("2026-07-27T16:11:37.012345", "2026-07-27T18:11:37.012345", "+02"),
    ("2026-12-31T23:00:00.001100", "2027-01-01T00:00:00.001100", "+01"),
    ("2026-10-25T00:30:00.999999", "2026-10-25T02:30:00.999999", "+02"),
    ("2026-10-25T01:30:00.999999", "2026-10-25T02:30:00.999999", "+01"),
])
def test_local_offset_at_observation(instant, local, zone):
    d = datetime.fromisoformat(instant).replace(tzinfo=timezone.utc)
    result = local_date(d, C.QTimeZone(b"Europe/Paris"))
    assert offset(result) == zone
    assert result.replace(tzinfo=None) == datetime.fromisoformat(local)


def frame(meta):
    first = 2**55+100
    return Frame(np.ones(60000, dtype=complex), first, 20_000, origin=first,
                 center=1.e7, meta=meta)


def test_same_interval_at_all_replay_speeds_and_in_pause(pair):
    a, b = pair
    ref = frame({})
    meta = {"time": dict(time_domain="utc_qualified", sample_anchor=str(ref.origin+2000),
                         utc="2026-12-27T16:11:36.600000+00:00", uncertainty_s=.001,
                         method="PPS simulée")}
    f = replace(ref, meta=meta)
    cfg = Config(b=FFT(400))
    aw, bw, _ = Engine(cfg).process(f)
    a.restore({"seconds": 1.})
    b.restore({"seconds": .4})
    for speed in (1, 10):
        for scope, rows in ((a, aw), (b, bw)):
            scope.reset()
            for index, row in enumerate(rows):
                scope.push(row)
                if index % speed == 0:
                    scope.flush()
            scope.flush()
        assert a.shown[0].count == 10 and a.shown[0].mid == pytest.approx(.5)
        assert a._tick(a.shown[0]) == "17:11:37"
        assert b.shown[0].count == 2
        expected_seconds = (bw[0].start + bw[1].stop-2*ref.origin)/(2*ref.fs)
        assert b.shown[0].mid == pytest.approx(expected_seconds)
        assert b.shown[0].context.utc_origin == a.shown[0].context.utc_origin
        assert b.shown[0].mid != pytest.approx(.2)  # FIR delay in source IQ coordinates
        stamp = moment(b.shown[0], b.shown[0].mid, "local", zone=b.zone)[0]
        assert stamp.microsecond == round((.5+expected_seconds)*1.e6)
        cursor = details(a.shown[0], "local", zone=a.zone)
        assert all(text in cursor for text in ("17:11:36,500000", "17:11:37,500000", "UTC+01",
                                               "PPS simulée", "incertitude 0,001 s"))
        a.freeze()
        a.push(replace(aw[-1], start=aw[-1].stop+4000, stop=aw[-1].stop+6000, t0=3.2, t1=3.3))
        assert a._tick(a.shown[0]) == "17:11:37"
        a.freeze(False)
        assert None in a.shown and a.line_at(3.1) is None


def test_separate_visibility_shared_clock_and_profile_migration(pair, tmp_path):
    a, b = pair
    rows = Engine().process(frame({}))[0]
    for scope in (a, b):
        assert scope.profile.clock_visible and scope.profile.clock_mode == "local"
        scope.push(rows[0])
        scope.flush()
    a.clock.icon.click()
    assert not a.profile.clock_visible and b.profile.clock_visible
    b.clock.actions["utc"].trigger()
    assert all(scope.profile.clock_mode == "utc" for scope in (a, b))
    assert not a.waterfall.getAxis("left")._tickLevels[0]
    assert a.spectrum.getAxis("left").width() == a.waterfall.getAxis("left").width()
    b.clock.icon.click()
    a.clock.icon.click()
    assert a.profile.clock_visible and not b.profile.clock_visible
    profile = tmp_path/"display.json"
    profile.write_text(json.dumps([s.settings() for s in (a, b)]))
    for channel, settings in zip("AB", json.loads(profile.read_text())):
        other = Scope(channel)
        other.restore(settings)
        assert other.profile.clock_mode == "utc" and other.profile.clock_visible == (channel == "A")
        other.restore({"utc_axis": False, "version": 1})
        assert other.profile.clock_mode == "relative"
        other.restore({"utc_axis": True})
        assert other.profile.clock_mode == "utc"
        with pytest.raises(ValueError):
            other.restore({"clock_mode": "wall"})
        other.deleteLater()


def test_pc_time_is_live_only_and_never_qualified(pair):
    a, _ = pair
    f = frame({})
    pc = dict(pc_anchor=f.origin+2000, pc_rx_utc="2026-12-27T16:11:37.100000Z",
              time={"time_domain": "relative", "host_rx_monotonic_ns": 10**12})
    context = AxisContext.from_frame(replace(f, meta=pc))
    sample = Spectrum(np.arange(20.), np.ones(20), f.first, f.first+2000, 0., .1, 15., context=context)
    a.push(sample)
    a.flush()
    assert a._tick(a.shown[0]).startswith("t +") and "inconnue" in a.clock_label.text()
    a.set_live(True)
    a.flush()
    assert "PC ≈" in a.clock_label.text() and "17:11:37" in a._tick(a.shown[0])
    assert not a.utc and a.shown[0].utc(.05) is None
    a.set_clock("utc")
    assert a._tick(a.shown[0]).startswith("16:11:37") and not a.utc
    assert "réception indicative" in details(a.shown[0], "utc", True)
    a.set_live(False)
    a.flush()
    assert a._tick(a.shown[0]).startswith("t +")
    for malformed in ({"pc_anchor": 7.}, {"pc_rx_utc": "2026-01-01"}, {"pc_rx_utc": None}):
        bad = AxisContext.from_frame(replace(f, meta={**pc, **malformed}))
        assert bad.pc_origin is None and bad.utc_origin is None


def test_repeated_hour_and_segment_break(pair):
    a, _ = pair
    d = datetime.fromisoformat("2026-10-25T00:00:00+00:00")
    ctx = AxisContext(1, 0, None, "UTC", d, None)
    for i in range(2):
        a.push(Spectrum(np.arange(10.), np.ones(10), 10*i, 10*i+10, 3600*i, 3600*i+3600, 1.,
                        segment=str(i), context=ctx))
    a.flush()
    assert a.shown[1] is None
    assert a._tick(a.shown[0]) == "02:30:00 +02"
    assert a._tick(a.shown[2]) == "02:30:00 +01"
    assert time_label(a.shown[0], "utc", digits=3) == "00:30:00,000"


def painted_geometry(scope):
    # Rendering can queue another axis layout. Check the actual view boxes
    # after paint, not just the requested size of the two left axes.
    for _ in range(2):
        W.QApplication.processEvents()
        scope.canvas.viewport().grab()
    level, clock = (plot.getAxis("left") for plot in (scope.spectrum, scope.waterfall))
    upper, lower = (box.sceneBoundingRect() for box in (scope.spectrum.vb, scope.box))
    assert level.width() == clock.width() > 0
    assert upper.left() == lower.left() and upper.right() == lower.right()
    assert upper.isValid() and lower.isValid()
    return level.width(), upper, lower


@pytest.mark.parametrize("index", [0, 1], ids=["A", "B"])
def test_elapsed_digits_levels_and_hidden_clock_keep_plot_geometry(pair, index):
    scope = pair[index]
    scope.restore(dict(clock_mode="relative", seconds=0., history=3, db_div=1))
    clock = scope.waterfall.getAxis("left")
    level = scope.spectrum.getAxis("left")
    reference = painted_geometry(scope)
    ctx = AxisContext(1, 0, None, "UTC", datetime(2026, 1, 1, tzinfo=timezone.utc), .001)
    fs = 10_000
    start = 8*fs
    times, labels = [], []
    # The first lines cross 10 s. Change FFT length and dynamic range twice,
    # from tenths of a dB to a 3-digit level and back.
    for n, floor, peak in ((20_000, -8.7, -8.6), (20_000, -182., -110.),
                           (200, -9.6, -9.5), (200, -185., -100.),
                           (20, -86., -80.), (20, -5.5, -5.4)):
        scope.set_fft(fs, FFT(n))
        hz = np.arange(-n//2, n//2)*fs/n
        power = np.full(n, 10**(floor/10))
        power[0] = 10**(peak/10)
        scope.push(Spectrum(hz, power, start, start+n, start/fs, (start+n)/fs, 1.5*fs/n, context=ctx))
        scope.flush()
        assert painted_geometry(scope) == reference
        times.append(clock._tickLevels[0][-1][1])
        spacing, ticks = level.tickValues(*level.range, level.height())[0]
        labels.extend(level.tickStrings(ticks, 1, spacing))
        start += n
    assert times[:2] == ["t +9 s", "t +11 s"]
    assert len({len(text) for text in times[2:]}) > 1 and all("," in text for text in times[2:])
    assert any(text.startswith("-1") and len(text) >= 6 for text in labels)
    assert any(text.endswith(",5") for text in labels)
    assert all(text[-2] == "," for text in labels)
    scope.clock.icon.click()
    assert not clock._tickLevels[0] and painted_geometry(scope) == reference
    pair[1-index].clock.actions["utc"].trigger()
    assert not clock._tickLevels[0] and painted_geometry(scope) == reference
    scope.clock.icon.click()
    assert clock._tickLevels[0][-1][1].startswith("00:00:12,")
    assert painted_geometry(scope) == reference
    scope.clock.actions["relative"].trigger()
    assert clock._tickLevels[0][-1][1] == times[-1]
    assert painted_geometry(scope) == reference


def test_partial_line_and_more_visible_rows_keep_nominal_clock_precision(pair):
    scope, _ = pair
    fs, n = 2_000_000, 2000
    scope.set_fft(fs, FFT(n))
    scope.restore(dict(clock_mode="relative", line_ffts=15))
    hz = np.arange(-n//2, n//2)*fs/n
    power = np.full(n, 1.e-10)
    reference = painted_geometry(scope)
    # A 15 ms line retains the same clock precision from its first FFT
    # through completion, even when the axis can no longer label every row.
    for i in range(301):
        start = 9999*fs + i*n
        scope.push(Spectrum(hz, power, start, start+n, start/fs, (start+n)/fs, 1.5*fs/n))
        if i in (0, 13, 14, 15, 29, 149, 299, 300):
            scope.flush()
            assert painted_geometry(scope) == reference
            ticks = scope.waterfall.getAxis("left")._tickLevels[0]
            assert ticks and all(len(label.split(",")[1].removesuffix(" s")) == 3 for _, label in ticks)
    assert len(ticks) < len(scope.shown) and scope.shown[-1].count == 1
