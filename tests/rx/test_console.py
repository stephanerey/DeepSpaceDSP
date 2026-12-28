"""G01, G03–G07, G11, G13, G14. Toutes les écritures restent dans tmp_path."""
from dataclasses import replace
from decimal import Decimal
import os
import time
import numpy as np
import pytest
from PyQt5 import QtCore as C, QtWidgets as W, QtGui as G, QtTest
from deepspace.dial import Dial,frequency
from deepspace.dsp import Config, FFT
from deepspace.gui import Observatory
from deepspace.model import Law, RF, Frame
from deepspace.radio import RadioLink
from deepspace.station import physical, sky, station_rf, legacy, displaced, rebase, retuned_law
from deepspace.storage import Reader
from deepspace.timeline import simulation


@pytest.fixture(scope="module")
def app():
    os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
    os.environ.setdefault("QT_QPA_FONTDIR","C:/Windows/Fonts")
    return W.QApplication.instance() or W.QApplication([])


def wait(w,until,limit=6):
    stop=time.perf_counter()+limit
    while not until():
        W.QApplication.processEvents()
        if time.perf_counter()>stop:
            pytest.fail(str((w.notice.text(),w.pipe.error,w.pipe.reason)))
        time.sleep(.003)
    w.tick()
    for v in w.scope.values():
        v.flush()
    w.status()
    assert not w.pipe.error


@pytest.fixture
def window(app,tmp_path):
    w=Observatory(tmp_path)
    w.show()
    wait(w,lambda:w.pipe.useful>=22)
    try:
        yield w
    finally:
        w.close()
        deadline=time.monotonic()+4
        while w.isVisible() and time.monotonic()<deadline:
            QtTest.QTest.qWait(20)
        assert not w.isVisible() and w.pipe.done.is_set()


def test_saved_2m_profile_and_simulation_offsets(app,tmp_path):
    """Régression du profil de capture à +122055 Hz rechargé à 20 kéch/s."""
    from dataclasses import asdict
    from deepspace.storage import publish
    (tmp_path/".local").mkdir()
    q=122055.02273694731
    publish(tmp_path/".local"/"processing.json",dict(version=1,config=asdict(Config(Law(q),31))))
    w=Observatory(tmp_path)
    w.show()
    try:
        wait(w,lambda:w.pipe.product is not None)
        assert w.pipe.last.fs==2e6 and w.radio is None and not w.pipe.live
        assert w.pipe.product.row.hz[np.argmax(w.pipe.product.power)]==0
        a,b=w.vfo.values()
        assert a.value==8400000000 and not a.readonly
        assert b.value==Decimal(8400000000)+Decimal(str(q))
        previous=b.value
        a.adjust(10000)
        wait(w,lambda:w.pipe.last.center==100010000 and w.pipe.product
             and w.pipe.product.row.acquisition.rf.center==100010000)
        assert a.value==8400010000 and b.value==previous
        assert w.pipe.product.row.hz[np.argmax(w.pipe.product.power)]==0
        assert w.cfg.law.q==pytest.approx(q-10000)
        for _ in range(3):
            b.adjust(1)
        wait(w,lambda:w.cfg.law.q==pytest.approx(q-9997))
        QtTest.QTest.qWait(260)
        assert b.value==previous+3
        assert w.radio is None and w.sim_pending is None
        w.demo()
        wait(w,lambda:w.pipe.product is not None)
        assert w.pipe.last.fs==20_000
        a.adjust(-10000)
        wait(w,lambda:w.pipe.last.center==99990000 and w.pipe.product
             and w.pipe.product.row.acquisition.rf.center==99990000)
        assert not w.findChild(W.QAbstractButton,'applyChange')
        assert a.value==8399990000 and w.pipe.keep_sky
        first=next(f for f in w.pipe.history if f.center==99990000)
        assert first.meta["simulation_transition"]["b_centered"]
        assert w.cfg.law.evaluate(first.t0)[0]==pytest.approx(0,abs=1e-8)
        assert w.cfg.law.slope==2 and not w.pipe.reason
        w.demo()
        wait(w,lambda:w.pipe.product is not None)
        b.adjust(100000)
        wait(w,lambda:w.pipe.last and w.pipe.last.fs==2e6 and w.pipe.product is not None)
        assert w.pipe.last.fs==2e6 and w.rf.center==100e6 and w.cfg.law.bias==100000
    finally:
        w.close()
        QtTest.QTest.qWait(180)


def test_g01_digit_wheel_and_keyboard(app):
    d=Dial("A")
    d.resize(390,40)
    d.show()
    changes=[]
    steps=[]
    d.edited.connect(changes.append)
    d.stepChanged.connect(steps.append)
    d.telemetry(200_000_000)
    assert not changes
    pos=next(r.center() for _,k,r,_ in d._items() if k==4)
    for count in (30,30,30,30,-120):
        wheel=G.QWheelEvent(pos,pos,C.QPoint(),C.QPoint(0,count),C.Qt.NoButton,
                            C.Qt.NoModifier,C.Qt.NoScrollPhase,False)
        app.sendEvent(d,wheel)
    assert changes==[200010000,200000000]
    QtTest.QTest.keyClick(d,C.Qt.Key_Down)
    QtTest.QTest.keyClick(d,C.Qt.Key_Up)
    assert changes[-2:]==[199990000,200000000]
    d.begin()
    d.editor.setText("200,125 MHz")
    d.accept()
    assert changes[-1]==200125000
    d.begin()
    d.editor.setText("128 kHz")
    QtTest.QTest.keyClick(d.editor,C.Qt.Key_Escape)
    assert d.value==changes[-1]
    d.telemetry(8400000120)
    d.change_digit(10)
    QtTest.QTest.keyClick(d,C.Qt.Key_Up)
    assert steps[-1]==10**10 and changes[-1]==18400000120
    d.ranges=[(20,40,5),(100,200,5)]
    d.telemetry(30)
    for bad in (-5,41,33,999):
        assert not d.propose(bad)
    d.adjust(80)
    assert d.value==110 and changes[-1]==110
    assert d.propose(30)
    assert frequency("8.400000120 GHz")==8400000120
    with pytest.raises(ValueError):
        frequency("000.200.125.000 Hz")
    d.close()


def finite(w,cfg,rf,seconds=.2,station=None):
    w.rf=rf
    w.start("Simulation",lambda _:simulation(fs=2_000_000,tone=cfg.law.q,slope=0,center=rf.center,
            seconds=seconds,block=40000),cfg,realtime=False,station=station)
    wait(w,w.pipe.done.is_set)


def test_g03_g04_two_centers_and_no_hardware(window):
    w=window
    cfg=Config(Law(122055.02),31)
    finite(w,cfg,RF(200e6))
    v=w.vfo
    assert v["B"].value==Decimal("200122055.02")
    row=w.scope["B"].last
    assert row.enbw==pytest.approx(96.774193548)
    assert row.hz[1]-row.hz[0]==pytest.approx(64.516129)
    assert row.t1-row.t0==pytest.approx(.0155)
    line=w.scope["A"].shown[-1]
    w.select("A",128000,128000,line.t0,line.t1)
    assert w.pick["b_hz"]==pytest.approx(5944.98)
    assert w.cfg==cfg
    for name in ("SDRBridge","Simulation","Fichier","Relecture A"):
        w.mode=name
        w.identify()
        assert v["A"].readonly
        with pytest.raises(ValueError,match="lecture seule"):
            w.request_radio({"center":199e6})
    w.mode="Simulation"
    v["B"].adjust(1)
    w.end_gesture()
    assert w.cfg.law.q==122056.02 and w.radio is None
    w.identify()
    assert v["B"].value==Decimal("200122056.02")
    with pytest.raises(ValueError,match="Hors bande"):
        w.digital(replace(w.cfg,law=Law(999999)))


def test_g05_g06_g11_table_and_independent_fft(window):
    w=window
    law=Law(table=((0,3120),(100,3320)),phase0=.027,source="table",target="test")
    w.configure(replace(w.cfg,law=law))
    wait(w,lambda:w.pipe.product and w.pipe.product.row.acquisition.cfg.law==law)
    a,b=w.scope.values()
    p=w.pipe
    rev=p.revision
    line=next(x for x in reversed(a.shown) if x and x.law==law)
    w.select("A",3200,3250,line.t0,line.t1)
    w.configure(w.cfg)
    assert w.cfg.law==law and p.revision==rev
    old=p.product
    a.freeze()
    w.request_fft("A",FFT(4000))
    assert w.cfg.a.n==2000
    a.freeze(False)
    w.request_fft("A",FFT(4000))
    wait(w,lambda:p.product.count>old.count)
    assert p.revision==rev and p.product.first==old.first
    assert w.cfg.law==law
    w.request_fft("B",FFT(2000))
    assert p.revision==rev+1 and w.cfg.b.n==2000
    w.request_fft("B",FFT(2000))  # Idempotent, y compris si une table pilote B.
    wait(w,lambda:p.revision==rev+1 and p.product and p.product.row.acquisition.cfg.b.n==2000)
    assert w.cfg.a.n==4000 and p.previous[-1].first==old.first
    assert len([m for t,m in p.log if "· processing " in m])==3
    w.vfo["B"].adjust(1)
    w.end_gesture()
    assert w.cfg.law==replace(law,bias=1)
    w.return_prediction()
    assert w.cfg.law==law
    w.adjust.setChecked(True)
    w.band(w.epoch_q()-900,w.epoch_q()+1100)
    assert w.cfg.law==replace(law,bias=100) and w.cfg.factor==10
    w.cancel_change()
    assert not w.adjust.isChecked() and w.cfg.law.bias==100


def test_rbw_updates_during_cumulative_and_specialized_mode(window):
    w=window
    b=w.scope["B"]
    w.modes.mode.setCurrentIndex(1)
    b.mode.setCurrentText("Cumul B")
    old=w.cfg
    rev=w.pipe.revision
    assert w.pipe.product and b.rbw.value.text()=="RBW 2 Hz"
    b.rbw.finer.click()
    b.rbw.wider.click()
    QtTest.QTest.qWait(200)
    assert w.pipe.cfg==old and w.pipe.revision==rev
    b.rbw.finer.click()
    b.rbw.finer.click()
    wait(w,lambda:w.cfg.b.n==4000)
    assert w.pipe.revision==rev+1 and b.rbw.value.text()=="RBW 500 mHz"
    assert not w.findChild(W.QAbstractButton,"applyFftB")
    assert not w.findChild(W.QAbstractButton,"applyChange")
    b.rbw.propose(FFT(40_000))
    wait(w,lambda:w.pipe.cfg.b.n==40_000)
    assert b.rbw.value.text()=="RBW 50 mHz"
    assert b.curve.xData is None and b.image.image is None
    w.tick()
    assert "reste" in b.fft_label.text() and "20 s" in b.status.text()
    assert 18 < w.pipe.remaining["B"] <= 20
    b.rbw.propose(old.b)
    wait(w,lambda:b.last and b.last.enbw==pytest.approx(3.))
    assert w.cfg==old and w.pipe.revision==rev+3


def test_rbw_while_recording_keeps_writer_and_earlier_product(window):
    w=window
    b=w.scope["B"]
    b.mode.setCurrentText("Instantané")
    w.begin_record("A")
    capture=w.pipe.recording
    old=w.pipe.product
    try:
        b.rbw.finer.click()
        wait(w,lambda:w.pipe.product and w.pipe.product.row.acquisition.cfg.b.n==2000)
        assert w.pipe.recording is capture and w.pipe.cfg.b.n==2000
        assert w.pipe.previous[-1].first==old.first
        b.rbw.finer.click()
        b.freeze()
        QtTest.QTest.qWait(200)
        b.freeze(False)
        assert w.pipe.cfg.b.n==2000 and b.rbw.value.text()=="RBW 1 Hz"
    finally:
        w.pipe.end_record()


def test_rf_conversion_submits_only_valid_edits(window):
    w=window
    rev=w.pipe.revision
    fi=w.rf.center
    chain=w.chain
    chain.load(w.station)
    chain.refresh(fi,0)
    chain.test.setText("8,4 GHz")
    QtTest.QTest.qWait(230)
    assert w.pipe.revision==rev
    chain.preset.click()
    wait(w,lambda:w.pipe.revision>rev)
    assert w.rf.center==fi and sky(w.rf)==Decimal(str(fi))+7100_000_000
    chain.grid.item(0,0).setText("invalide")
    QtTest.QTest.qWait(230)
    assert w.pipe.revision==rev+1
    chain.grid.item(0,0).setText("7,2 GHz")
    wait(w,lambda:w.pipe.revision==rev+2)
    assert w.rf.center==fi and sky(w.rf)==Decimal(str(fi))+7200_000_000


def test_g06_epoch_and_locked_dial(window):
    w=window
    w.start("Simulation",lambda _:simulation(seconds=60.1),Config(),realtime=False)
    wait(w,w.pipe.done.is_set)
    assert w.epoch_q()==3240
    p=w.pipe.product
    assert p.row.hz[np.argmax(p.power)]==0
    w.panels["B"].lock.click()
    w.vfo["B"].adjust(1)
    assert w.gesture is None
    w.panels["B"].lock.click()
    w.vfo["B"].adjust(1)
    w.end_gesture()
    assert w.cfg.law.slope==2 and w.cfg.law.bias==1


def test_g07_linear_exports_and_freeze(window):
    w=window
    fs=2000
    t=np.arange(1000)/fs
    iq=np.concatenate([amp*np.exp(2j*np.pi*hz*t) for amp,hz in ((.8,50),(.45,60),(.2,150))]).astype("complex64")
    f=Frame(iq,0,fs,200e6)
    w.rf=RF(f.center)
    w.start("Simulation",lambda _:[f],Config(Law(),1),realtime=False)
    wait(w,w.pipe.done.is_set)
    b=w.scope["B"]
    b.freeze()
    assert w.product_kind()=="cumulative"
    h=np.hanning(1001)[:-1]
    power=abs(np.fft.fftshift(np.fft.fft(iq.reshape(3,-1)*h),axes=1))**2/(fs*np.sum(h*h))
    for kind,ref,n in (("cumulative",power.mean(axis=0),3),("last",power[-1],1)):
        path=w.export(None if n==3 else kind)
        r=Reader(path)
        row=r.results()[0]
        assert row["windows"]==n and row["product"]==kind
        assert row["used_s"]==pytest.approx(n*.5)
        with np.load(path/row["data"]) as arrays:
            np.testing.assert_allclose(arrays["psd_FS_Hz"],ref,atol=2e-10,rtol=1e-5)
    w.mode="Relecture B"
    with pytest.raises(ValueError,match="IQ A absents"):
        w.export()


def test_g13_inversion_and_center_rebase():
    rf=RF(100e6,((8500e6,-1),),1,30.)
    assert rf.a(8400000120)==-150
    assert sky(rf,-151)==8400000121
    # Le centre effectif comprend également la correction amont de 30 Hz.
    assert physical(rf,8400000120)==99999850
    assert sky(replace(rf,center=99999850))==8400000120
    for sigma in (-1,1):
        a=replace(rf,sigma=sigma)
        b=replace(a,center=100010000.25)
        law=Law(table=((0,-150),(10,-100)),bias=.02)
        shifted=rebase(law,a,b)
        assert shifted.bias==.02
        assert abs(sky(b,shifted.evaluate(4)[0])-sky(a,law.evaluate(4)[0]))<Decimal(".00001")
        assert displaced(law,-1).table==law.table


def test_auto_center_only_outside_the_effective_passband():
    f=Frame(np.ones(20,complex),20_000_000,2e6,meta={"bandwidth_hz":1_536_000})
    old=RF(136_900_000)
    cfg=Config(Law(100_000),1000)
    edge=RF(136_233_000)
    assert retuned_law(f,cfg,old,edge,True)==(Law(767_000),False)
    beyond=RF(edge.center-.25)
    assert retuned_law(f,cfg,old,beyond,True)==(Law(),True)
    assert retuned_law(f,cfg,old,beyond,False)==(Law(767_000.25),False)
    assert retuned_law(f,cfg,old,old,True)==(cfg.law,False)
    table=Law(table=((0,10),(100,210)),phase0=.2,target="test",source="table",valid_until=90.)
    new=RF(135_900_000)
    moved,centered=retuned_law(f,replace(cfg,law=table),old,new,True)
    assert centered and replace(moved,bias=0.)==rebase(table,old,new)
    assert moved.evaluate(f.t0)[0]==0 and moved.evaluate(f.t0+1)[0]==2
    expired=replace(table,valid_until=5.)
    assert retuned_law(f,replace(cfg,law=expired),old,new,True)==(rebase(expired,old,new),False)


def test_g13_g14_burst_while_recording_and_readback(window):
    w=window
    rf=RF(1300e6,((7100e6,1),))
    link=RadioLink()
    link.bind("test")
    w.rf=rf
    w.start("SoapySDR",lambda _:simulation(fs=2e6,block=40000,center=rf.center,slope=0),
            Config(Law(122055.02),31),live=True,link=link)
    w.ranges=[(1200e6,1400e6,1)]
    wait(w,lambda:w.pipe.product is not None)
    a,b=w.vfo.values()
    assert a.value==8400000000 and b.value==Decimal("8400122055.02")
    w.toggle_fi()
    assert a.value==1300000000 and b.value==Decimal("1300122055.02")
    w.toggle_fi()
    w.begin_record()
    for _ in range(5):
        a.adjust(25000)
    wait(w,lambda:w.waiting)
    assert w.pipe.recording
    assert link.take()==(1,{"center":1300125000})
    assert link.take() is None
    assert a.value==8400125000 and a.readonly
    assert w.rf.center==w.pipe.last.center==1300000000
    assert b.value==Decimal("8400122055.02")


def test_g14_correction_and_archive(window,tmp_path):
    w=window
    profile=legacy(dict(chain=((7100e6,1),)))
    profile["stages"][0]["correction"]="12.34"
    rf=station_rf(1300e6,profile)
    assert sky(rf)==Decimal("8400000012.34")
    assert sky(rf,3240)==Decimal("8400003252.34")
    assert sky(RF(1300e6,((9700e6,-1),)))==8400000000
    finite(w,Config(Law(122055.02),31),rf,station=profile)
    path=w.export()
    w.station_profile=legacy({})
    w.replay(path)
    wait(w,w.pipe.done.is_set)
    assert w.vfo["B"].value==Decimal("8400122067.36")
    assert w.station==profile and w.station_profile==legacy({})
    assert w.radio is None
    updated=legacy(dict(chain=((7200e6,1),)))
    old=w.pipe.product
    assert old is not None
    w.convert(updated)
    wait(w,w.pipe.done.is_set)
    assert any(product is old for product in w.pipe.previous)
    w.request_fft("B",FFT(512))
    wait(w,w.pipe.done.is_set)
    assert w.station==updated and w.rf==station_rf(1300e6,updated)
    assert w.pipe.product.row.acquisition.cfg.b.n==512
    assert any(product is old for product in w.pipe.previous)


def test_finished_iq_file_reconfigures_without_reopening_dialog(window,monkeypatch):
    from deepspace import formats
    w=window
    opened=[]
    def stream(path):
        opened.append(path.name)
        return simulation(seconds=1.5,block=2000)
    monkeypatch.setattr(formats,"iter_wav",stream)
    monkeypatch.setattr(W.QFileDialog,"getOpenFileName",lambda *a:("sample.wav",""))
    w.open_file()
    wait(w,lambda:w.mode=="Fichier" and w.pipe.done.is_set())
    old=w.pipe.product
    w.request_fft("B",FFT(512))
    wait(w,w.pipe.done.is_set)
    assert w.pipe.product.row.acquisition.cfg.b.n==512
    assert any(product is old for product in w.pipe.previous)
    assert opened==["sample.wav","sample.wav"]


@pytest.mark.parametrize("product",["F","B"])
def test_decimated_replay_rbw_and_time_grid(window,product):
    from deepspace.pipeline import Pipeline
    w=window
    path=w.sessions/"decimated"
    source=Pipeline(Config())
    source.record(path,"AFBS",dict(provenance="simulation"))
    source.start(simulation(seconds=3,block=20000))
    assert source.done.wait(6) and not source.error
    w.speed.setCurrentIndex(w.speed.count()-1)
    w.replay(path,cfg=Config(Law(100.),10,b=FFT(512)),product=product)
    wait(w,w.pipe.done.is_set)
    assert w.cfg.law==Law() and w.cfg.factor==1 and w.cfg.b.n==512
    w.request_fft("B",FFT(256))
    wait(w,w.pipe.done.is_set)
    assert w.cfg.b.n==256 and w.pipe.product.row.acquisition.cfg==w.cfg
    w.request_fft("A",FFT(512))
    wait(w,lambda:not w.jobs)
    row=w.scope["A"].last
    assert row is not None and len(row.hz)==512
    assert 0<row.t1<=w.pipe.last.t0+len(w.pipe.last.iq)/w.pipe.last.fs
    assert row.t1-row.t0==pytest.approx(512/w.pipe.last.fs)
