"""G04/G06/G09/G12/G14. Recette isolée du poste, sans appel au pilote ni écriture de session source."""
import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def run():
    cli=argparse.ArgumentParser()
    cli.add_argument("--out",type=Path,default=ROOT/".local/refonte/console")
    cli.add_argument("--scale",type=float,choices=(1.,1.25,1.5),default=1.)
    cli.add_argument("--voyager",type=Path,help="Copie locale de l’atelier synthétique à rejouer")
    args=cli.parse_args()
    os.environ["QT_QPA_PLATFORM"]="offscreen"
    os.environ["QT_SCALE_FACTOR"]=str(args.scale)
    os.environ.setdefault("QT_QPA_FONTDIR","C:/Windows/Fonts")
    from PyQt5 import QtCore as C,QtWidgets as W
    from deepspace.atelier import Workshop
    from deepspace.gui import Observatory
    from deepspace.dsp import Config,FFT
    from deepspace.model import RF,Law
    from deepspace.station import legacy
    from deepspace.timeline import simulation

    W.QApplication.setAttribute(C.Qt.AA_EnableHighDpiScaling)
    app=W.QApplication([])
    app.setStyle("Fusion")
    out=args.out.resolve()
    out.mkdir(exist_ok=True,parents=True)
    pct=round(100*args.scale)
    report=dict(data="simulation",scale=pct,images={})
    with tempfile.TemporaryDirectory() as home:
        w=Observatory(home)
        w.show()
        def settle(seconds=.12):
            end=time.perf_counter()+seconds
            while time.perf_counter()<end:
                app.processEvents()
                time.sleep(.005)
        def finish():
            deadline=time.perf_counter()+28
            while not w.pipe.done.is_set() or w.jobs:
                settle(.015)
                if time.perf_counter()>deadline:
                    raise TimeoutError(w.notice.text())
            w.tick()
            for v in w.scope.values():
                v.flush()
            w.status()
            settle()
            assert not w.pipe.error,w.pipe.error
        def snap(name,widget=None):
            widget=widget or w
            settle(.22)
            image=widget.grab()
            assert image.save(str(out/(name+".png")))
            report["images"][name]=dict(logical=[widget.width(),widget.height()],
                       physical=[image.width(),image.height()],dpr=image.devicePixelRatioF())
            if widget is w:
                for v in w.scope.values():
                    for plot in (v.spectrum,v.waterfall):
                        assert plot.isVisible() and plot.height()>30
                for item in (w.stop_btn,w.rec,*w.vfo.values(),w.export_button,w.modes.action):
                    assert item.isVisible() and w.rect().contains(C.QRect(item.mapTo(w,C.QPoint()),item.size())),item.objectName()
        try:
            a,b=w.scope.values()
            w.resize(round(1366/args.scale),round(768/args.scale))
            w.rf=RF(1300e6,((7100e6,1),))
            profile=legacy(dict(chain=w.rf.chain))
            profile.update(name="Bande X · PLL 7,1 GHz")
            profile["stages"][0].update(reference="Référence simulée",error="0.05")
            def station(_):
                for f in simulation(seconds=60.1,center=w.rf.center):
                    clock=dict(time_domain="utc_qualified",utc="2026-12-27T16:10:37+00:00",
                               sample_anchor="0",uncertainty_s=.001,method="simulation")
                    yield replace(f,meta=dict(f.meta,time=clock))
            w.start("Simulation",station,Config(),realtime=False,station=profile)
            finish()
            w.modes.mode.setCurrentIndex(1)
            w.modes.target.setCurrentText("Sonde simulée")
            w.notice.setText("Simulation   ·   suivi +2 Hz/s   ·   maximum du cumul B à 0 Hz")
            assert w.vfo["A"].value==8400000000 and w.vfo["B"].value==8400003240
            assert b.last is not None
            a.spectrum.setXRange(2850,3510,padding=0)
            b.spectrum.setXRange(-65,65,padding=0)
            a.clock.actions["local"].trigger()
            snap("compact-"+str(pct))
            assert w.width()<=round(1366/args.scale) and w.height()<=round(768/args.scale)
            if args.scale==1:
                w.resize(1390,840)
                snap("station-locale")
                w.conversions()
                snap("chaine",w.inspectors[w.inspector])
                w.inspectors[w.inspector].hide()
                b.clock.actions["utc"].trigger()
                snap("station-utc")
                b.clock.icon.click()
                snap("heure-b-masquee")
                a.clock.icon.click()
                b.clock.icon.click()
                snap("heure-a-masquee")
                a.clock.icon.click()
                b.edit()
                snap("affichage",b._editor)
                b._editor.reject()
                a.restore(dict(line_ffts=15))
                w.modes.mode.setCurrentIndex(0)
                w.rf=RF(200e6)
                cfg=Config(Law(122055.02),31)
                def direct(_):
                    for f in simulation(fs=2e6,seconds=2.68632,center=200e6,tone=128000,slope=0,amplitude=.025,block=40000):
                        yield replace(f,gain=30.,meta=dict(f.meta,bandwidth_hz=1536000.,agc=True))
                w.start("Simulation",direct,cfg,realtime=True)
                finish()
                a.restore(dict(rf_axis=True))
                line=a.shown[-1]
                w.select("A",128000,128000,line.t0,line.t1)
                a.mark(128000,line.mid)
                report["g04"]=dict(A=float(w.vfo["A"].value),B=float(w.vfo["B"].value),selection=w.pick,
                    spectra=w.pipe.product.parameters())
                snap("recepteur")
                w.resize(1920,1080)
                snap("recepteur-1920")
                w.resize(1390,840)
                if args.voyager:
                    src=args.voyager
                    ref=json.loads((src/"atelier.json").read_text(encoding="utf-8-sig"))
                    assert ref["simulated"],"Atelier synthétique requis pour cette recette"
                    folder=shutil.copytree(src,Path(home)/"sessions"/"exercice")
                    work=Workshop(w,folder)
                    report["voyager"]={}
                    for key in ("table","fixed","table-retour"):
                        if key!="table":
                            work.replay(fixed=key=="fixed")
                        finish()
                        work.update()
                        p=w.pipe.product
                        hz,power=p.row.hz,p.power
                        bins=np.flatnonzero(abs(hz)<=25)
                        peak=hz[bins[np.argmax(power[bins])]]
                        ratio=power[np.argmin(abs(hz))]/power[(abs(hz)>=100)&(abs(hz)<=500)].mean()
                        reference=ref["fixed" if key=="fixed" else "table"]
                        np.testing.assert_allclose([peak,ratio],[reference["peak_in_25hz"],reference["center_ratio"]],rtol=1.e-5)
                        report["voyager"][key]=dict(peak_hz=float(peak),center_ratio=float(ratio),windows=p.count)
                        if key=="table":
                            snap("voyager")
                            law=w.cfg.law
                            w.request_fft("A",FFT(4000))
                            finish()
                            assert w.pipe.product is p and w.cfg.law==law and law.table
                            report["voyager"]["fft_a_preserves_b"]=True
        finally:
            w.close()
            settle()
            assert not w.isVisible()
    (out/("console-"+str(pct)+".json")).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8")
    print(report["images"])


if __name__=="__main__":
    run()
