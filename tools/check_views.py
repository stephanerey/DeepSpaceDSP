"""AC04 · Exercise both display widgets, without a radio or the capture service."""
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import platform
from time import perf_counter_ns

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ["SystemRoot"]) / "Fonts"))

import numpy as np
import psutil
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W
from pyqtgraph import __version__ as pg_version

from deepspace.dsp import Config, Engine
from deepspace.gui import STYLE
from deepspace.timeline import simulation
from deepspace.views import Scope, app_icon


def main():
    out = Path(__file__).resolve().parents[1] / "proof"
    out.mkdir(exist_ok=True)
    app = W.QApplication([])
    app.setStyle("Fusion")
    app.setFont(G.QFont("Segoe UI", 9))
    main = W.QMainWindow()
    main.setStyleSheet(STYLE)
    main.setWindowIcon(app_icon())
    main.resize(1350, 680)
    a, b = Scope("A"), Scope("B")
    a.restore({"history": 240})
    b.restore({"seconds": 0.})
    for view, title, side in [(a, "A   /   Entrée simulée   ·   20 kéch/s", C.Qt.LeftDockWidgetArea),
                              (b, "B   /   Canal corrigé   ·   2 kéch/s", C.Qt.RightDockWidgetArea)]:
        dock = W.QDockWidget(title)
        dock.setWidget(view)
        main.addDockWidget(side, dock)
    main.show()
    app.processEvents()
    cfg = Config()
    engine = Engine(cfg)
    params = dict(fs=20000, seconds=24., seed=20261226, tone=3120., slope=2.,
                  gaps=((160000, 162000),), spur=(-3970., .14))
    digest = hashlib.sha256()
    for frame in simulation(**params):
        digest.update(frame.iq.tobytes())
        wide, narrow, _ = engine.process(frame)
        for row in wide:
            a.predict(cfg.law.evaluate((row.t0 + row.t1) * .5)[0], uncertainty=15.)
            a.push(row)
        for row in narrow:
            b.push(row)
    a.set_band(2120., 4120.)
    a.flush()
    b.flush()
    app.processEvents()
    assert a.line_at(8.05) is None and b.line_at(8.05) is None
    assert b.last.hz[b.last.psd.argmax()] == 0.
    assert main.grab().save(str(out / "vues.png"))
    durations = []
    for i in range(100):
        start = perf_counter_ns()
        for view in (a, b):
            view.restore({"palette": "Aurore" if i % 2 == 0 else "Océan"})
        app.processEvents()
        main.grab()
        durations.append((perf_counter_ns() - start) / 1e6)
    report = dict(platform=platform.platform(), python=platform.python_version(),
                  qt=C.QT_VERSION_STR, pyqtgraph=pg_version, backend=app.platformName(),
                  simulation=params, processing=asdict(cfg), iq_sha256=digest.hexdigest(),
                  dimensions=[main.width(), main.height()],
                  rows=[len(v.shown) for v in (a, b)],
                  measurement="Alternance de palettes A et B, événements Qt et capture synchrone. Sans acquisition.",
                  rss_MiB=psutil.Process().memory_info().rss / 2**20, trials_ms=durations,
                  p95_ms=float(np.percentile(durations, 95)), target_ms=250)
    (out / "vues.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print({k: v for k, v in report.items() if k != "trials_ms"})
    main.close()


if __name__ == "__main__":
    main()
