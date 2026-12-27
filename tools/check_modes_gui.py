"""G08. Captures offscreen sur six mesures de données simulées, sans matériel ni profil utilisateur."""
import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def synthetic(kind):
    """Deterministic A streams. No files are read or written."""
    from deepspace.model import Frame
    from deepspace.pulsar import delays
    from deepspace.timeline import simulation
    from deepspace.spectroscopy import HI_REST
    seed = 20261226
    if kind=="tone":
        yield from simulation(seconds=24)
        return
    rng = np.random.default_rng(seed)
    fs = 64000
    center = HI_REST if kind=="line" else 100e6
    seconds = {"flux":12,"line":12,"pulsar":16,"echo":10}[kind]
    if kind=="pulsar":
        channels = 64
        freq = (center+np.fft.fftfreq(channels,1/fs))/1e6
        shifts = np.rint(1000*delays(freq,26.)).astype(int)
    for start in range(0,seconds*fs,6400):
        index = start+np.arange(6400)
        t = index/fs
        x = .06*(rng.normal(size=len(t))+1j*rng.normal(size=len(t)))
        if kind=="flux":
            x *= np.where((t<4)|(t>=8),1.125,1.)
        elif kind=="line" and t[0]>=6:
            # Broaden the synthetic line with a frequency-selective random component.
            freq = np.fft.fftfreq(len(x),1/fs)
            x = np.fft.ifft(np.fft.fft(x)*(1+.44*np.exp(-.5*((freq-1000)/320)**2)))
        elif kind=="echo":
            f = np.fft.fftfreq(len(x),1/fs)
            x = np.fft.ifft(np.fft.fft(x)*(1+.9*np.exp(-.5*((f-1000)/60)**2)))
        elif kind=="pulsar":
            z = np.fft.fft(x.reshape(-1,channels),axis=-1)
            phase = (index[::channels,None]//channels-shifts[None,:])%128
            z *= 1+.8*np.exp(-.5*((phase-32)/3)**2)
            x = np.fft.ifft(z,axis=-1).ravel()
        yield Frame(x.astype("c8"),start,fs,center,session="G08-"+kind,gain=12.,
                    meta=dict(agc=False,seed=seed,format="CF32",quality=dict(simulated=True)))


def wait(app,condition,timeout=12.):
    from PyQt5 import QtCore as C
    end = monotonic()+timeout
    while not condition():
        if monotonic()>end:
            raise TimeoutError("Délai dépassé pendant la simulation G08")
        app.processEvents()
        C.QThread.msleep(5)
    app.processEvents()


def exercise(app,w,folder,width,height):
    from deepspace import mode_analysis as calc
    from deepspace.dsp import Config,FFT
    from deepspace.model import RF,Law
    from deepspace.spectroscopy import HI_REST
    from deepspace.mode_views import summary
    w.resize(width,height)
    w.show()
    app.processEvents()
    m = w.modes
    doc = dict(qualification="Simulation déterministe, IQ A synthétiques, aucune entrée RF",
               width=w.width(),height=w.height(),dpr=w.devicePixelRatioF(),captures=[],measurements={})

    def shoot(name):
        m.refresh()
        app.processEvents()
        w.repaint()
        app.processEvents()
        filename = name+".png"
        if not w.grab().save(str(folder/filename)):
            raise OSError("Capture impossible")
        doc["captures"].append(filename)

    def start(kind):
        w.rf = RF(HI_REST if kind=="line" else 100e6,((8300e6,1),) if kind=="tone" else ())
        cfg = Config() if kind=="tone" else Config(law=Law(),a=FFT(1600 if kind=="line" else 6400),factor=32)
        w.start("Simulation",lambda _:synthetic(kind),cfg,realtime=False)
        wait(app,lambda:w.pipe.done.is_set() and not w.pipe.render)
        if w.pipe.error:
            raise ValueError(w.pipe.error)
        for scope in w.scope.values():
            scope.flush()
        w.status()
        m.refresh()

    def setup(mode,duration,**fields):
        m.mode.setCurrentText(mode)
        m.show_page(m.search_page)
        m.entry.setCurrentText(calc.RECENT)
        m.duration.setText(str(duration))
        for name,value in fields.items():
            m.fields[name].setText(str(value))
        m.refresh()

    def measure(name):
        if not m.action.isEnabled():
            raise ValueError(m.status.text())
        m.action.click()
        wait(app,lambda:not w.jobs)
        if not m.result_visible():
            raise RuntimeError(w.notice.text())
        item = m.result
        doc["measurements"][name] = dict(mode=item.mode,origin=item.origin,
                                         summary=summary(item),input=item.settings["input"])
        print(name,summary(item),flush=True)
        shoot(name)

    start("tone")
    setup(calc.EXPLORE,8)
    measure("exploration")
    setup(calc.DSN,20,span=40,step=.1)
    m.target.setCurrentText("Test Doppler")
    m.show_page("Doppler")
    m.fields["nominal"].setText(str(w.rf.sky(3120.)))
    m.fields["epoch"].setText("t = 0 s, origine des IQ")
    m.fields["source"].setText("Générateur de simulation")
    m._record_target()
    shoot("sonde-doppler")
    m.show_page("Recherche")
    shoot("sonde-recherche")
    measure("sonde")
    for title,name in [("Témoins","sonde-temoins"),("Doppler","sonde-prediction"),
                       ("Fiche et provenance","sonde-fiche")]:
        m.view.choice.setCurrentText(title)
        shoot(name)
    start("flux")
    setup(calc.FLUX,12,seconds=.1)
    measure("continuum")
    start("line")
    setup(calc.HI,6,width=3500)
    m.entry.setCurrentText(calc.PICK)
    count = int(6*w.pipe.last.fs)
    w.pick = dict(start=0,stop=count,segment=w.pipe.last.segment,view="A")
    m.refresh()
    m.save_off.click()
    wait(app,lambda:not w.jobs)
    w.pick.update(start=count,stop=2*count)
    m.refresh()
    measure("hi")
    start("echo")
    setup(calc.ECHO,10,center=1000,width=250,outer=1000)
    measure("echo")
    start("pulsar")
    setup(calc.PULSAR,16,period=.128,dm=26,channels=64,bins=128,trial=250)
    m.target.setCurrentText("Injection 128 ms")
    measure("pulsar")
    m.view.choice.setCurrentText("Phase / fréquence")
    shoot("pulsar-canaux")
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=ROOT/".local"/"refonte"/"modes")
    parser.add_argument("--width",type=int,default=1390)
    parser.add_argument("--height",type=int,default=840)
    args = parser.parse_args()
    folder = args.out.resolve()
    if any(folder==p or p in folder.parents for p in (ROOT/"proof",ROOT/"sessions")):
        raise ValueError("Choisir un dossier de travail distinct de proof et sessions")
    folder.mkdir(parents=True,exist_ok=True)
    os.environ["QT_QPA_PLATFORM"]="offscreen"
    if sys.platform=="win32":
        os.environ.setdefault("QT_QPA_FONTDIR",str(Path(os.environ["SystemRoot"])/"Fonts"))
    from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W
    from deepspace.gui import Observatory
    W.QApplication.setAttribute(C.Qt.AA_EnableHighDpiScaling)
    app = W.QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setFont(G.QFont("Segoe UI",9))
    with TemporaryDirectory(prefix="deepspace-g08-") as tmp:
        window = Observatory(Path(tmp))
        try:
            result = exercise(app,window,folder,args.width,args.height)
            (folder/"g08.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        finally:
            wait(app,lambda:not window.jobs)
            window.close()
            app.processEvents()


if __name__=="__main__":
    main()
