"""G10 · Comparaison en deux processus indépendants depuis la racine du dépôt.

    python -B tools/check_gui_load.py --repo .local/refonte/base --out .local/refonte/gui_avant.json
    python -B tools/check_gui_load.py --repo .                   --out .local/refonte/gui_apres.json
    python -B tools/check_gui_load.py --repo . --rx137           --out .local/refonte/charge137.json

Même séquence de 60 millions de paires CS16. Toutes les mesures concernent
la fenêtre complète hors écran, sans ouvrir de SDR ni lancer de capture.
"""
import argparse
from contextlib import chdir
from dataclasses import asdict, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter, process_time

import numpy as np
import psutil

ROOT = Path(__file__).resolve().parents[1]
OUT = (ROOT/".local"/"refonte").resolve()
SECONDS = 30
SAMPLE_S = .020
COMMANDS = [i+.5 for i in range(SECONDS)]


def percentiles(values):
    if not values:
        return None
    return dict(count=len(values),median=float(np.median(values)),
                p95=float(np.percentile(values,95)),maximum=max(values))


def rate(times):
    live = [t for t in times if 0<=t<SECONDS]
    return dict(count=len(live),per_s=len(live)/SECONDS,
                between_first_last_hz=(len(live)-1)/(live[-1]-live[0]) if len(live)>1 else None,
                intervals_ms=percentiles([1e3*(b-a) for a,b in zip(live,live[1:])]))


def benchmark(repo, home, rx137=False):
    # Le processus ne charge qu'une version de l'application.
    sys.dont_write_bytecode = True
    sys.path.insert(0,str(repo))
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["PYQTGRAPH_QT_LIB"] = "PyQt5"
    os.environ.setdefault("QT_QPA_FONTDIR","C:/Windows/Fonts")
    from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W
    from deepspace import gui
    from deepspace.dsp import Config, FFT
    from deepspace.model import RF
    from tools import endurance
    from tools.charge import queue_bytes
    for module in (gui, endurance):
        if Path(module.__file__).resolve().parents[1]!=repo:
            raise RuntimeError(f"Chargement hors dépôt de {module.__name__}")
    if (endurance.FS,endurance.SEED,endurance.N)!=(2_000_000,20261226,65536):
        raise ValueError("Le profil de génération CS16 a changé")

    W.QApplication.setAttribute(C.Qt.AA_EnableHighDpiScaling)
    app = W.QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    app.setFont(G.QFont("Segoe UI",9))
    app.setQuitOnLastWindowClosed(False)
    window = gui.Observatory(home)
    window.timer.stop()
    window.pipe.close()
    window.resize(1390,840)
    window.show()
    window.rf = RF(137e6 if rx137 else 100e6)
    window.light_display()
    window.cum.setChecked(True)
    window.scope["A"].restore(dict(trace="Moyenne",palette="Océan",rf_axis=False))
    window.scope["B"].restore(dict(trace="Instantané",palette="Océan",rf_axis=False))
    app.processEvents()
    digest = sha256()
    cfg = Config(factor=1000,a=FFT(65536),b=FFT(4000))
    if rx137:
        from deepspace.dsp import Law
        cfg = Config(Law(),factor=1000,a=FFT(2000),b=FFT(1000))

    def frames(_):
        for frame in endurance.source(SECONDS,digest):
            if rx137:
                frame = replace(frame,center=137e6,gain=30.,
                                meta=dict(frame.meta,bandwidth_hz=8e6,agc=False))
            yield frame

    ticks, batches, commands, samples = [],[],[],[]
    paints, fresh = {k:[] for k in "AB"}, {k:[] for k in "AB"}
    shutdown = Event()
    process = psutil.Process()
    viewports = {v.canvas.viewport():key for key,v in window.scope.items()}

    class Observer(C.QObject):
        post = C.pyqtSignal(object)
        pending = None
        failure = None
        finished = None

        def edit(self,payload):
            i,posted = payload
            record = dict(index=i,posted_s=posted-start,qt_dispatch_ms=(perf_counter()-posted)*1000,
                          palette=("Aurore","Océan")[i%2])
            commands.append(record)
            self.pending = record
            window.scope["A"].restore({"palette":record["palette"]})

        def eventFilter(self,widget,event):
            if event.type()==C.QEvent.Paint and widget in viewports:
                now = perf_counter()-start
                key = viewports[widget]
                paints[key].append(now)
                row = window.scope[key].last
                if row is not None and (not fresh[key] or fresh[key][-1][1]!=row.stop):
                    fresh[key].append((now,row.stop))
                if key=="A" and self.pending is not None:
                    record,self.pending = self.pending,None
                    # Le filtre précède le dessin. Mesurer au retour dans la boucle Qt.
                    C.QTimer.singleShot(0,lambda:self.painted(record))
            return False

        def painted(self,record):
            record["latency_ms"] = 1000*(perf_counter()-start-record["posted_s"])

        def finish(self):
            now = perf_counter()-start
            if pipe.done.is_set() and self.finished is None:
                self.finished = now
            if self.finished is not None and now>=SECONDS:
                if not pipe.render and all(v.last is v.history.last for v in window.scope.values()):
                    app.quit()
            if now>=SECONDS+12 or pipe.error:
                self.failure = pipe.error or "Durée dépassée"
                app.quit()

    observer = Observer()
    observer.post.connect(observer.edit,C.Qt.QueuedConnection)
    window.timer.timeout.connect(lambda:ticks.append(perf_counter()-start))
    window.batch.connect(lambda entries:batches.append((perf_counter()-start,len(entries))))
    watchdog = C.QTimer(interval=12)
    watchdog.timeout.connect(observer.finish)
    for viewport in viewports:
        viewport.installEventFilter(observer)

    def inputs():
        # Émission indépendante des éventuels ralentissements du fil graphique.
        for i,at in enumerate(COMMANDS):
            if shutdown.wait(max(0,start+at-perf_counter())):
                return
            observer.post.emit((i,perf_counter()))

    def sample():
        while not shutdown.is_set():
            now = perf_counter()-start
            queued = queue_bytes(pipe.work,False)+queue_bytes(pipe.disk,True)+pipe.waiting_bytes
            samples.append(dict(s=now,rss=process.memory_info().rss,iq_queue_bytes=queued,
                                work=pipe.work.qsize(),disk=pipe.disk.qsize(),render_bytes=pipe.render_bytes,
                                lag_ms=1000*pipe.lag,accepted=pipe.timeline.stats["accepted"]))
            shutdown.wait(SAMPLE_S)

    start_cpu = process_time()
    start = perf_counter()
    window.start("Simulation",frames,cfg,realtime=True,live=True)
    pipe = window.pipe
    if pipe.speed!=1 or pipe.recording or app.platformName()!="offscreen":
        raise RuntimeError("Profil de mesure invalide")
    threads = [Thread(target=target,daemon=True) for target in (sample,inputs)]
    for thread in threads:
        thread.start()
    window.timer.start()
    watchdog.start()
    try:
        app.exec_()
        elapsed = perf_counter()-start
        cpu = process_time()-start_cpu
        size = [window.width(),window.height()]
        visible = {key:scope.canvas.isVisible() for key,scope in window.scope.items()}
        settings = {key:scope.settings() for key,scope in window.scope.items()}
    finally:
        shutdown.set()
        for thread in threads:
            thread.join(2)
        for viewport in viewports:
            viewport.removeEventFilter(observer)
        watchdog.stop()
        window.timer.stop()
        pipe.close()
        clean = window.close()
        app.processEvents()

    live = [x for x in samples if x["s"]<=SECONDS]
    if not live:
        raise RuntimeError("Aucune mesure de ressources")
    peaks = {k:max(row[k] for row in live) for k in ("rss","iq_queue_bytes","work","disk","render_bytes")}
    latency = percentiles([x["latency_ms"] for x in commands if "latency_ms" in x])
    missing = pipe.timeline.stats["missing"]
    losses = {k:v for k,v in pipe.counts.items() if k.endswith("_lost")}
    accepted = pipe.timeline.stats["accepted"]
    checks = dict(completed=bool(clean and pipe.done.is_set() and not pipe.error and not observer.failure),
                  views=all(visible.values()) and all(fresh.values()),
                  no_loss=not (missing or pipe.counts["unknown_loss"] or any(losses.values())) and accepted==SECONDS*endurance.FS,
                  commands=bool(latency and latency["count"]==len(COMMANDS) and latency["p95"]<=250),
                  queues=peaks["iq_queue_bytes"]<=256*2**20,rss=peaks["rss"]<=2048*2**20)
    return dict(
        repository=os.path.relpath(repo,ROOT),gui_sha256=sha256(Path(gui.__file__).read_bytes()).hexdigest(),
        environment=dict(python=platform.python_version(),qt=C.QT_VERSION_STR,numpy=np.__version__,
                         platform=app.platformName(),window=size,visible=visible),
        source=dict(fs=endurance.FS,duration_s=SECONDS,seed=endurance.SEED,block=endurance.N,
                    format="CS16",sha256=digest.hexdigest(),recording=False,profile="Simulation 137 MHz" if rx137 else "G10"),
        processing=asdict(cfg),display=settings,accepted_iq=accepted,missing_iq=missing,lost_iq=losses,
        counters=dict(pipe.counts),wall_s=elapsed,source_finished_s=observer.finished,
        accepted_per_s=accepted/observer.finished if observer.finished else None,
        cpu_one_core_percent=cpu*100/elapsed,peaks=peaks,lag_ms=percentiles([x["lag_ms"] for x in live]),
        resource_samples=len(live),probe_period_s=SAMPLE_S,
        ticks=rate(ticks),batches=rate([t for t,_ in batches]),
        paint={key:rate(seq) for key,seq in paints.items()},
        fresh_paint={key:rate([t for t,_ in seq]) for key,seq in fresh.items()},
        last_rendered_iq={key:seq[-1][1] if seq else None for key,seq in fresh.items()},
        commands=commands,latency_ms=latency,checks=checks,failure=observer.failure or pipe.error,
        notes=["Cadence sur les 30 premières secondes, démarrage inclus. Un Paint frais exige un nouveau bloc FFT.",
               "Latence entre l’émission hors du fil Qt et le retour à la boucle après peinture de la palette A.",
               "Pics de files et de mémoire échantillonnés. Ni enregistrement disque ni essai d’endurance."])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--rx137",action="store_true",help="B centré, FFT A de 1 ms et FFT B de 500 ms. IQ synthétiques.")
    opts = parser.parse_args()
    repo, output = opts.repo.resolve(),opts.out.resolve()
    if not (repo/"deepspace"/"gui.py").is_file():
        parser.error("Dépôt DeepSpaceDSP attendu")
    if output.parent!=OUT or output.suffix.lower()!=".json" or output.exists():
        parser.error("Choisir un nouveau JSON directement dans .local/refonte")
    OUT.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(prefix="g10-",dir=OUT) as directory, chdir(directory):
        report = benchmark(repo,Path(directory),opts.rx137)
    with output.open("x",encoding="utf-8") as file:
        json.dump(report,file,indent=2,ensure_ascii=False,allow_nan=False)
        file.write("\n")
    print(json.dumps({k:v for k,v in report.items() if k not in ("commands","display")}))
    if not all(report["checks"].values()):
        raise SystemExit(1)


if __name__=="__main__":
    main()
