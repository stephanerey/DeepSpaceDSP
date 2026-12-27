"""AC04 · Run widgets against the real DSP rows with no physical SDR."""
import json
from dataclasses import replace

import numpy as np
from PyQt5 import QtCore as C, QtWidgets as W
import pytest

from deepspace.appearance import DisplayEditor, TRACES
from deepspace.dsp import Config, Engine, Spectrum
from deepspace.model import Frame
from deepspace.views import Scope, app_icon


@pytest.fixture
def scopes(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = W.QApplication.instance() or W.QApplication([])
    app.setStyle("Fusion")
    main = W.QMainWindow()
    main.setWindowIcon(app_icon())
    main.resize(1200, 620)
    widgets = []
    for channel, side in (("A", C.Qt.LeftDockWidgetArea), ("B", C.Qt.RightDockWidgetArea)):
        dock = W.QDockWidget(channel)
        dock.setObjectName("dock" + channel)
        widget = Scope(channel)
        dock.setWidget(widget)
        widgets.append(widget)
        main.addDockWidget(side, dock)
    main.show()
    app.processEvents()
    yield app, main, widgets[0], widgets[1]
    main.close()
    main.deleteLater()
    app.processEvents()


def row(i=0, power=1.):
    return Spectrum(np.arange(-10., 10.), np.full(20, power), 20*i, 20*(i+1), i, i+1, 1., 8.)


def test_dual_ac04(scopes, tmp_path):
    app, main, a, b = scopes
    b.restore({"seconds": 0.})
    cfg = Config()
    pipeline = Engine(cfg)
    t = np.arange(60000)/20000
    rng = np.random.default_rng(20261226)
    noise = (.15*rng.standard_normal(len(t)) + .15j*rng.standard_normal(len(t)))
    iq = (noise + .2*np.exp(2j*np.pi*(3120*t + t*t))).astype("complex64")
    frame = Frame(iq, 2**53 + 1, 20000, origin=2**53 + 1)
    wide, narrow, _ = pipeline.process(frame)
    signals = []
    a.bandChanged.connect(lambda *args: signals.append(args))
    a.set_band(2320, 3920)
    assert not signals
    a.band.setRegion((2000, 4100))
    assert signals[-1] == (2000, 4100)
    for r in wide:
        a.predict(cfg.law.evaluate((r.t0 + r.t1)/2)[0], uncertainty=10.)
        a.push(r)
    for r in narrow:
        b.push(r)
    a.flush()
    b.flush()
    app.processEvents()
    assert a.isVisible() and b.isVisible() and a.envelope.isVisible()
    assert a.image.image.shape == (len(wide), 2000)
    assert b.image.image.shape == (len(narrow), 1000)
    assert b.curve.xData[b.curve.yData.argmax()] == 0.
    picked = []
    b.selected.connect(lambda *selection: picked.append(selection))
    b._select(C.QPointF(0., .5), C.QPointF(0., .5), True)
    _, _, t0, t1 = picked.pop()
    line = b.line_at((t0+t1)/2)
    assert line.start == narrow[0].start and line.start - line.radius == frame.first
    a.mark(line.q, line.mid)
    assert a.cross.value() == pytest.approx(3120. + 2. * line.mid)
    b._select(C.QPointF(2., 2.5), C.QPointF(4., .1), True)
    assert picked.pop() == (4., 2., t0, narrow[2].t1)
    assert "pente indéfinie" not in b.status.text() and "Hz/s" in b.status.text()
    assert "puissance" in b.measure(-5., 5.)
    assert main.grab().save(str(tmp_path/"duo.png"))
    layout = main.saveState()
    for dock in main.findChildren(W.QDockWidget):
        dock.setFloating(True)
        assert dock.isFloating()
        dock.close()
    assert main.restoreState(layout)
    assert all(not dock.isFloating() for dock in main.findChildren(W.QDockWidget))


def test_freeze_holds_pixels_and_masks_gaps(scopes):
    app, _, a, b = scopes
    for i in range(3):
        a.push(row(i, i+1.))
    a.flush()
    app.processEvents()
    a.freeze()
    app.processEvents()
    pixels = a.canvas.grab().toImage()
    a.push(replace(row(5), gap=True))
    a.flush()
    app.processEvents()
    assert a.canvas.grab().toImage() == pixels
    assert a.last.t1 == 3.
    a.freeze(False)
    assert a.last.t1 == 6. and not a.holes.path().isEmpty()
    assert a.line_at(4.) is None
    s = []
    a.selected.connect(lambda *args: s.append(args))
    a._select(C.QPointF(1., .5), C.QPointF(2., 4.5), True)
    assert not s
    b.push(row(0, 1.))
    b.push(row(1, 3.))
    b.flush()
    assert len(b.shown) == 1 and np.allclose(b.shown[0].values, 2.)
    b.cumulative(row().hz, np.full(20, 100.))
    b.flush()
    assert np.allclose(b.curve.yData, 20.) and np.allclose(b.image.image, 10*np.log10(2))
    b.restore({"seconds": 2., "aggregation": "Maximum"})
    for i in range(2, 6):
        b.push(row(i, float(i)))
    b.cumulative(None, None)
    b.flush()
    assert len(b.shown) == 2 and np.allclose(b.shown[1].values, 5.)
    b.restore({"history": 2})
    b.push(row(6, 8.))
    b.flush()
    assert b.shown[0].t0 == 4.


def test_traces_do_not_change_science(scopes):
    _, _, a, b = scopes
    first, second = row(0, 4.), row(1, .5)
    first.psd.flags.writeable = False
    second.psd.flags.writeable = False
    a.push(first)
    a.flush()
    a.pin()
    a.push(second)
    a.flush()
    values = [.5, 2.25, .5, 4., 4.*10**(-.6), .5, 4., .5/4.]
    for mode, value in zip(TRACES, values, strict=True):
        a.mode.setCurrentText(mode)
        np.testing.assert_allclose(a.curve.yData, 10*np.log10(value))
    a.restore({"trace": "Instantané", "fill": False, "threshold": -45., "show_threshold": True,
               "grid": False, "palette": "Aurore", "color": "#fac776", "db_div": 5})
    a.spectrum.setXRange(-3., 3., padding=0)
    a.fit()
    assert np.all(first.psd == 4.) and np.all(second.psd == .5)
    assert a.threshold.value() == -45. and a.threshold.isVisible()
    b.restore(json.loads(json.dumps(a.settings())))
    assert b.settings() == a.settings()
    b.restore({"palette": "Personnalisée", "ticks": [[0., "#112233"], [1., "#abcdef"]]})
    assert b.settings()["palette"] == "Personnalisée"
    editor = DisplayEditor(b, b.profile, (np.arange(5.), np.arange(4.)))
    editor.palette.setCurrentText("Thermique")
    editor.accept()
    assert editor.profile.palette == "Thermique"
    for patch in ({"history": 0}, {"floor": 0., "ceiling": -3.}, {"version": 3},
                  {"palette": "?"}, {"trace": "?"}, {"contrast": float("nan")}):
        with pytest.raises(ValueError):
            a.restore(patch)
    a.clear_trace()
    a.reset()
    assert a.last is None and a.image.image is None
