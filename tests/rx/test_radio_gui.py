"""G02–G03. Aucun appel à une bibliothèque ou un récepteur réels."""
from concurrent.futures import ThreadPoolExecutor
import ctypes as c
import json
from threading import Event, get_ident
from time import monotonic
from types import SimpleNamespace

import pytest
from PyQt5 import QtCore as C, QtTest, QtWidgets as W
from deepspace import adapters, soapy_native as native
from deepspace.live import open_live
from deepspace.radio import RadioLink, validate
from deepspace.radio_ui import RadioInspector
from deepspace.timeline import Timeline


class Driver:
    def __init__(self):
        self.center = 200e6
        self.agc = True
        self.stage = 3
        self.gain = 30.
        self.options = {("bias",):"false", (1,0,"bias"):"2", ("filter",):"low"}
        self.writes = []
        self.read_count = 0
        self.powered = False
        self.closed = False
        self.owner = get_ident()

    def getNumChannels(self, direction):
        assert self.owner==get_ident() and direction==1
        return 2

    def getFrequency(self,*path):
        return self.center

    def setFrequency(self,*args):
        self.writes.append(args)
        self.center = round(args[-1]/10)*10+.25

    def getFrequencyRange(self,*path):
        return [native.Range(100e6,300e6,1),native.Range(1.2e9,1.4e9,5)]

    def getSampleRate(self,*path):
        return 2e6

    def listSampleRates(self,*path):
        return [1e6,2e6]

    def listBandwidths(self,*path):
        return [1e6,1.536e6]

    def getBandwidth(self,*path):
        return 1.536e6

    def setBandwidth(self,*args):
        self.writes.append(args)
        raise RuntimeError("Réouvrir pour modifier la bande")

    def getGainMode(self,*path):
        return self.agc

    def setGainMode(self,*args):
        self.writes.append(args)
        self.agc = args[-1]

    def hasGainMode(self,*path):
        return True

    def listGains(self,*path):
        return ["Indice LNA"]

    def getGainRange(self,*args):
        return native.Range(0,8,1) if len(args)==3 else native.Range(-10,50,.5)

    def getGain(self,*args):
        return self.stage if len(args)==3 else self.gain

    def setGain(self,*args):
        self.writes.append(args)
        if len(args)==4:
            self.stage = args[-1]
        else:
            self.gain = args[-1]

    def listClockSources(self):
        raise RuntimeError("Horloge non disponible")

    def getSettingInfo(self,*path):
        if path:
            return [SimpleNamespace(type=1,key="bias",name="Canal",range=native.Range(0,6,2))]
        return [SimpleNamespace(type=0,key="bias",name="Bias-T",description="Polarisation"),
                SimpleNamespace(type=3,key="filter",name="Filtre",options=["low","high"],
                                optionNames=["Bas","Haut"])]

    def writeSetting(self,*args):
        self.writes.append(args)
        self.options[args[:-1]] = args[-1]

    def readSetting(self,*args):
        return self.options[args]

    def setupStream(self,direction,fmt,channels):
        assert direction==1 and fmt=="CF32"
        return "RX"

    def activateStream(self,stream):
        self.powered = True
        return 0

    def readStream(self,stream,buffers,count,timeoutUs):
        assert self.powered and self.owner==get_ident()
        self.read_count += 1
        buffers[0][:100] = self.read_count
        return SimpleNamespace(ret=100,flags=0,timeNs=0)

    def deactivateStream(self,stream):
        self.powered = False

    def closeStream(self,stream):
        assert not self.powered

    def close(self):
        assert self.owner==get_ident() and not self.powered
        self.closed = True


@pytest.fixture
def api(monkeypatch):
    devices = []
    def factory(selector):
        devices.append(Driver())
        return devices[-1]
    api = SimpleNamespace(SOAPY_SDR_RX=1,SOAPY_SDR_CF32="CF32",SOAPY_SDR_TIMEOUT=-1,
                          SOAPY_SDR_OVERFLOW=-4,SOAPY_SDR_HAS_TIME=4,SOAPY_SDR_END_ABRUPT=8,
                          Device=factory)
    monkeypatch.setattr(adapters,"_driver",lambda:api)
    return devices


def source():
    return dict(name="SoapySDR",fs=2e6,
                soapy=dict(channel=0,device="driver=double",settings={"options":{"bias":True}}))


def test_owner_only_hot_commands_and_transients(api):
    link = RadioLink()
    warnings = []
    frames = open_live(source(),Event(),warnings.append,radio=link)
    timeline = Timeline()
    with ThreadPoolExecutor(max_workers=1) as owner:
        def receive():
            return timeline.accept(owner.submit(next,frames).result(timeout=2))[0]
        try:
            a = receive()
            assert warnings and not api[0].writes and api[0].owner != get_ident()
            ack, = link.poll()
            assert not ack["effective"]["options"]["bias"]
            assert "listClockSources()" in ack["capabilities"]["unavailable"]
            with pytest.raises(RuntimeError,match="actif"):
                adapters.soapy_capabilities("autre")
            link.submit({"gain":15})
            b = receive()
            assert "AGC" in link.poll()[0]["error"] and not api[0].writes
            assert b.segment == a.segment
            link.submit({"agc":False})
            c1 = receive()
            assert link.poll()[0]["changed"] and c1.gain==a.gain and c1.segment!=a.segment
            assert c1.first == b.end+100 and c1.iq[0]==4
            assert "radio_transition" not in b.meta
            t = c1.meta["radio_transition"]
            assert t["old"]["agc"] and not t["new"]["agc"] and t["first"]==c1.first
            assert t["transient_first"]==b.end and t["transient_iq"]==100
            link.submit({"gains":{"Indice LNA":6}})
            d = receive()
            assert link.poll()[0]["changed"]
            assert d.segment!=c1.segment and d.gain==c1.gain
            assert d.meta["gains"]["Indice LNA"]==6 and c1.meta["gains"]["Indice LNA"]==3
            link.submit({"options":{"filter":"high"},"channel_options":{"bias":4}})
            e = receive()
            assert link.poll()[0]["changed"] and e.segment!=d.segment
            assert api[0].writes[-2:]==[("filter","high"),(1,0,"bias","4")]
            token = link.submit({"center":200_010_001})
            with pytest.raises(RuntimeError,match="attente"):
                link.submit({"center":202e6})
            f = receive()
            ack, = link.poll()
            assert ack["revision"]==token and ack["rounded"]=={"center":200010000.25}
            assert f.center==ack["effective"]["center"] and len(api)==1
            assert f.meta["radio_transition"]["old"]["center"]==200e6
            assert f.meta["time"]["sample_anchor"]==str(f.first)
            link.submit({"bandwidth":1e6})
            g = receive()
            ack, = link.poll()
            assert ack["restart"] and "Réouvrir" in ack["error"] and g.segment==f.segment
            assert g.first==f.end and "radio_transition" not in g.meta
            before = len(api[0].writes)
            link.submit({"fs":1e6})
            receive()
            assert link.poll()[0]["restart"] and before==len(api[0].writes)
            link.submit({})
            receive()
            assert not link.poll()[0]["changed"] and before==len(api[0].writes)
        finally:
            owner.submit(frames.close).result(timeout=2)
    assert not api[0].powered and api[0].closed
    with pytest.raises(RuntimeError):
        link.submit({"agc":True})


def test_validation_and_partial_failure(api):
    caps = adapters.soapy_capabilities("double")
    assert caps["channels"]==2 and caps["sample_rates"]==[1e6,2e6]
    assert caps["fields"]["options.filter"]["names"]==["Bas","Haut"]
    assert caps["fields"]["channel_options.bias"]["type"]=="int"
    assert caps["fields"]["options.bias"]["type"]=="bool"
    assert "clock" not in caps["fields"] and not api[0].writes
    json.dumps(caps,allow_nan=False)
    for key,value in (("center",900e6),("center",1300000001),("channel_options.bias",3),
                      ("center",float("inf")),("options.bias","unknown")):
        with pytest.raises(ValueError):
            validate(key,value,caps["fields"][key])
    link = RadioLink()
    frames = adapters.soapy_frames(Event(),link=link)
    next(frames)
    link.poll()
    link.submit({"agc":False,"bandwidth":1e6})
    f = next(frames)
    state, = link.poll()
    assert state["changed"] and state["rejected"].keys()=={"bandwidth"}
    assert not f.meta["agc"] and f.meta["bandwidth_hz"]==1536000.
    assert "radio_transition" in f.meta and not api[0].writes
    frames.close()


def test_dll_owned_structures_and_overloads(monkeypatch):
    writes, freed = [],[]
    options = (native.S*2)(b"1",b"2")
    names = (native.S*2)(b"FM",b"AM")
    info = native.Info(b"notch",b"2",b"Filter",b"Reject",b"Hz",1,native.Range(1,2,1),2,options,names)
    entries = (native.Info*1)(info)
    def channel(device,direction,index,size):
        assert (device,direction,index)==(7,1,1)
        c.cast(size,c.POINTER(native.N))[0]=1
        return c.cast(entries,c.POINTER(native.Info))
    def release(ptr,size):
        assert size.value==1
        freed.append("info")
        ptr[0].range.low = 99
        ptr[0].names[0] = b"invalid"
    value = c.create_string_buffer(b"2")
    fake = SimpleNamespace(SoapySDRDevice_makeStrArgs=lambda d:7,
        SoapySDRDevice_unmake=freed.append, SoapySDRDevice_lastStatus=lambda:0,
        SoapySDRDevice_getChannelSettingInfo=channel,
        SoapySDRDevice_readChannelSetting=lambda *args:c.addressof(value),
        SoapySDRDevice_writeChannelSetting=lambda *args:writes.append(args) or 0,
        SoapySDRDevice_getGainElementRange=lambda *args:native.Range(1,9,2),
        SoapySDR_free=freed.append,SoapySDRArgInfoList_clear=release)
    monkeypatch.setattr(native,"library",lambda:fake)
    radio = native.Device("stub")
    item, = radio.getSettingInfo(1,1)
    assert item.range.minimum()==1 and item.options==["1","2"] and item.optionNames==["FM","AM"]
    assert item.key=="notch" and item.units=="Hz" and item.type==1
    assert radio.readSetting(1,1,"notch")=="2"
    assert radio.getGainRange(1,1,"LNA").step()==2
    radio.writeSetting(1,1,"notch","1")
    assert writes==[(7,1,1,b"notch",b"1")]
    radio.release()
    assert freed==["info",c.addressof(value),7]


@pytest.fixture
def desktop(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    app = W.QApplication.instance() or W.QApplication([])
    host = W.QWidget()
    inspector = RadioInspector(host,W.QLabel("Chaîne RF"))
    quick = inspector.quick_controls(host)
    inspector.resize(512,490)
    quick.setGeometry(0,490,355,31)
    host.resize(512,540)
    host.show()
    app.processEvents()
    yield app,inspector,quick
    host.close()
    host.deleteLater()
    app.processEvents()


def wait_until(app,predicate):
    end = monotonic()+2
    while not predicate() and monotonic()<end:
        app.processEvents()
        QtTest.QTest.qWait(8)
    assert predicate()


def test_inspector_typed_controls_and_late_reply(api,desktop):
    app,ui,quick = desktop
    intents, starts = [],[]
    ui.requested.connect(intents.append)
    ui.startRequested.connect(starts.append)
    for name in ("SDRBridge","Simulation","Fichier","Relecture"):
        ui.set_source(dict(name=name),True)
        ui.send({"center":200e6})
        assert not ui.active and not intents and not api
    ui.set_source(source(),False)
    assert not api and not starts
    ui.probe.click()
    wait_until(app,lambda:not ui.probing)
    assert len(api)==1 and api[0].owner!=get_ident()
    assert isinstance(ui.controls["options.bias"],W.QCheckBox)
    assert isinstance(ui.controls["options.filter"],W.QComboBox)
    assert not ui.controls["options.bias"].isEnabled() and not ui.controls["gain"].isEnabled()
    assert ui.controls["channel_options.bias"].read()==2
    assert "clock" not in ui.controls
    assert ui.start.isVisible() and not ui.findChild(W.QPushButton,"radio.apply")
    ui.start.click()
    assert starts[0]["soapy"]["settings"]=={}
    QtTest.QTest.keyClick(ui.controls["agc"],C.Qt.Key_Up)
    QtTest.QTest.keyClick(ui.controls["gain"],C.Qt.Key_Up)
    assert not intents and len(starts)==1
    ui.start.click()
    assert starts[1]["soapy"]["settings"]=={"agc":False,"gain":30.5}
    assert not api[0].writes
    ui.set_source(source(),True)
    link = RadioLink()
    frames = adapters.soapy_frames(Event(),session="one",link=link)
    next(frames)
    ready, = link.poll()
    assert ui.update_state(ready)
    app.processEvents()
    assert not quick.buttons["gain"].isEnabled() and quick.buttons["fs"].isVisible()
    assert not ui.probe.isEnabled() and not intents
    assert all(b.geometry().right()<quick.width() for b in quick.buttons.values())
    assert not ui.start.isVisible() and not ui.restart.isVisible()
    ui.controls["options.bias"].click()
    assert intents==[{"options":{"bias":True}}]
    ui.pending(intents[-1])
    assert not ui.refresh.isEnabled() and not quick.buttons["agc"].isEnabled()
    assert not ui.update_state(dict(ready,session="other",revision=1))
    ui.cancel()
    ui.refresh.click()
    assert intents[-1]=={}
    ui.show_chain()
    assert ui.tabs.currentWidget()==ui.chain and not ui.refresh.isVisible()
    ui.show_diagnostic()
    assert ui.tabs.currentWidget()==ui.raw and "channel_options" in ui.raw.toPlainText()
    ui.show_radio()
    assert ui.update_state(dict(ready,revision=1,restart=True,requested={"fs":1e6}))
    assert ui.restart.isVisible() and "Appliquer" not in ui.restart.text()
    assert ui.readers["fs"]()==1e6 and ui.values["fs"]==2e6
    ui.restart.click()
    assert starts[-1]["fs"]==1e6 and "options" not in starts[-1]["soapy"]["settings"]
    ui.set_source(source(),True)
    assert not ui.update_state(ready)
    assert not ui.update_state(dict(ready,revision=2))
    assert not api[-1].writes
    frames.close()


def test_inspector_live_edits_and_readback(api,desktop):
    """Un geste complet produit une seule commande, y compris à la perte de focus."""
    app,ui,quick = desktop
    link = RadioLink()
    frames = adapters.soapy_frames(Event(),link=link)
    intents = []
    ui.requested.connect(intents.append)
    ui.requested.connect(ui.pending)
    ui.set_source(source(),True)

    def receive(expected=None):
        if expected is not None:
            assert ui.busy and intents==[expected]
            link.submit(intents.pop())
        next(frames)
        ack, = link.poll()
        assert ui.update_state(ack)
        app.processEvents()
        assert not ui.busy and not intents

    try:
        receive()
        QtTest.QTest.keyClick(ui.controls["agc"],C.Qt.Key_Up)
        assert not ui.controls["gain"].isEnabled()
        receive({"agc":False})
        gain = ui.controls["gain"]
        assert gain.isEnabled() and quick.buttons["gain"].isEnabled()
        gain.setFocus()
        gain.selectAll()
        QtTest.QTest.keyClicks(gain,"24,5")
        assert not intents
        ui.controls["center"].setFocus()
        receive({"gain":24.5})
        ui.controls["gain"].setFocus()
        QtTest.QTest.keyClick(ui.controls["gain"],C.Qt.Key_Up)
        receive({"gain":25.})
        assert ui.controls["gain"].hasFocus()
        assert api[0].writes==[(1,0,False),(1,0,24.5),(1,0,25.)]

        center = ui.controls["center"]
        center.setFocus()
        center.selectAll()
        QtTest.QTest.keyClicks(center,"200010001")
        assert not intents
        QtTest.QTest.keyClick(center,C.Qt.Key_Return)
        receive({"center":200010001})
        assert ui.controls["center"].text()=="200010000,25" and "arrondi" in ui.status.text()

        quick._menu("gain")
        menu = quick.buttons["gain"].menu()
        edit = menu.findChild(W.QLineEdit,"quickEdit.gain")
        assert not menu.findChild(W.QPushButton,"quickApply.gain")
        QtTest.QTest.keyClick(edit,C.Qt.Key_Down)
        receive({"gain":24.5})
        QtTest.QTest.keyClick(ui.controls["agc"],C.Qt.Key_Down)
        receive({"agc":True})
        assert not ui.controls["gains.Indice LNA"].isEnabled() and not quick.buttons["gain"].isEnabled()
    finally:
        frames.close()


def test_inspector_invalid_input_refusal_restart_and_stale_editor(api,desktop,monkeypatch):
    app,ui,_ = desktop
    monkeypatch.setattr(Driver,"getSampleRateRange",
                        lambda *args:[native.Range(1e6,2e6,1000)],raising=False)
    link = RadioLink()
    frames = adapters.soapy_frames(Event(),link=link)
    intents, starts = [],[]
    ui.requested.connect(intents.append)
    ui.requested.connect(ui.pending)
    ui.startRequested.connect(starts.append)
    ui.set_source(source(),True)
    try:
        next(frames)
        assert ui.update_state(link.poll()[0])
        center = ui.controls["center"]
        center.setFocus()
        center.selectAll()
        QtTest.QTest.keyClicks(center,"900000000")
        QtTest.QTest.keyClick(center,C.Qt.Key_Return)
        assert not intents and "invalide" in ui.status.text()
        assert ui.controls["center"].text()=="200000000"

        def refuse(*args):
            raise RuntimeError("Polarisation refusée")
        api[0].writeSetting = refuse
        ui.controls["options.bias"].click()
        assert intents==[{"options":{"bias":True}}]
        link.submit(intents.pop())
        next(frames)
        assert ui.update_state(link.poll()[0])
        assert "Polarisation refusée" in ui.status.text()
        assert not ui.controls["options.bias"].isChecked() and not ui.restart.isVisible()

        rate = ui.controls["fs"].lineEdit()
        rate.setFocus()
        rate.selectAll()
        QtTest.QTest.keyClicks(rate,"1500000")
        assert not intents
        QtTest.QTest.keyClick(rate,C.Qt.Key_Return)
        assert intents==[{"fs":1.5e6}]
        link.submit(intents.pop())
        next(frames)
        assert ui.update_state(link.poll()[0])
        assert ui.restart.isVisible() and not starts and not api[0].writes
        ui.restart.click()
        assert starts[0]["fs"]==1.5e6
        center = ui.controls["center"]
        center.setFocus()
        center.selectAll()
        QtTest.QTest.keyClicks(center,"200100000")
        ui.set_source(source(),True)
        app.processEvents()
        assert not intents and not api[0].writes
    finally:
        frames.close()


def test_delayed_probe_cannot_apply_to_new_channel(desktop,monkeypatch):
    app,ui,_ = desktop
    unlock = Event()
    def probe(*args):
        unlock.wait(timeout=1)
        return {"fields":{"obsolete":{}},"effective":{}}
    monkeypatch.setattr(adapters,"soapy_capabilities",probe)
    ui.set_source(source(),False)
    ui.probe.click()
    ui.set_source(dict(name="SDRBridge"),False)
    unlock.set()
    wait_until(app,lambda:not ui.probing)
    assert not ui.fields and not ui.active


def test_unknown_loss_during_transition(api):
    link = RadioLink()
    warnings = []
    frames = adapters.soapy_frames(Event(),link=link,on_error=warnings.append)
    a = next(frames)
    link.poll()
    radio = api[0]
    normal = radio.readStream
    sequence = iter((0, -4, 0))
    def read(*args,**kwargs):
        return (SimpleNamespace(ret=-4,flags=0) if next(sequence)==-4
                else normal(*args,**kwargs))
    radio.readStream = read
    link.submit({"agc":False})
    b = next(frames)
    ack, = link.poll()
    transition = b.meta["radio_transition"]
    assert warnings and transition["unknown_loss"]
    assert transition["transient_epoch"]==a.epoch and transition["transient_first"]==a.end
    assert b.first==ack["first"]==0 and b.epoch==ack["epoch"]==a.epoch+1
    assert b.meta["quality"]["continuity"]=="unknown_loss"
    frames.close()


def test_stale_menu_and_failed_mandatory_read(api,desktop):
    app,ui,quick = desktop
    link = RadioLink()
    frames = adapters.soapy_frames(Event(),link=link)
    next(frames)
    ready, = link.poll()
    ui.set_source(source(),True)
    ui.update_state(ready)
    quick._menu("agc")
    delayed = quick.buttons["agc"].menu().actions()[0]
    requested = []
    ui.requested.connect(requested.append)
    ui.set_source(source(),True)
    ui.update_state(dict(ready,session="another"))
    delayed.trigger()
    assert not requested
    def unreadable(*args):
        raise RuntimeError("Récepteur indisponible")
    api[0].getFrequency = unreadable
    link.submit({"center":200010000})
    with pytest.raises(RuntimeError,match="indispensable"):
        next(frames)
    failure, = link.poll()
    assert failure["fatal"] and not failure["effective"] and api[0].closed


def test_native_capabilities_and_hot_readback(monkeypatch):
    """DLL simulée sans AGC, horloge ni commande Python de repli."""
    freed, writes, opened = [],[],[]
    ranges = (native.Range*1)(native.Range(1.2e9,1.4e9,10))
    correction = (native.Info*1)(native.Info(
        b"trim",b"1",b"Trim",b"Fine trim",b"ppm",2,native.Range(-5,5,.25),0,None,None))
    center = [1_300_000_000.]
    text = c.create_string_buffer(b"1")
    def table(seq,kind):
        def read(device,direction,index,size):
            assert direction==1 and index==0
            c.cast(size,c.POINTER(native.N))[0]=1
            return c.cast(seq,c.POINTER(kind))
        return read
    def tune(device,direction,index,hz,kwargs):
        writes.append((direction,index,hz))
        center[0] = hz
        return 0
    fake = SimpleNamespace(SoapySDRDevice_makeStrArgs=lambda d:opened.append(d) or 7,
        SoapySDRDevice_unmake=freed.append, SoapySDRDevice_lastStatus=lambda:0,
        SoapySDRDevice_getNumChannels=lambda d,direction:1,
        SoapySDRDevice_getFrequencyRange=table(ranges,native.Range),
        SoapySDRDevice_getChannelSettingInfo=table(correction,native.Info),
        SoapySDRDevice_readChannelSetting=lambda *args:c.addressof(text),
        SoapySDRDevice_getFrequency=lambda *args:center[0],
        SoapySDRDevice_setFrequency=tune,
        SoapySDRDevice_hasGainMode=lambda *args:False,
        SoapySDRDevice_getSampleRate=lambda *args:2e6,
        SoapySDRDevice_setupStream=lambda *args:42,
        SoapySDRDevice_activateStream=lambda *args:0,
        SoapySDRDevice_readStream=lambda *args:32,
        SoapySDRDevice_deactivateStream=lambda *args:0,
        SoapySDRDevice_closeStream=lambda *args:0,
        SoapySDR_free=lambda ptr:None,SoapySDRArgInfoList_clear=lambda *args:None)
    monkeypatch.setattr(native,"library",lambda:fake)
    monkeypatch.setattr(adapters,"_driver",lambda:native)
    link = RadioLink()
    frames = adapters.soapy_frames(Event(),device="double",link=link)
    first = next(frames)
    ready = link.poll()[0]
    fields = ready["capabilities"]["fields"]
    assert fields.keys()=={"center","channel_options.trim"}
    assert fields["channel_options.trim"]["ranges"]==[(-5.,5.,.25)]
    assert first.center==1.3e9 and not writes
    link.submit(dict(center=1_300_125_000))
    f = next(frames)
    assert f.center==1_300_125_000 and writes==[(1,0,1_300_125_000)]
    assert link.poll()[0]["changed"] and f.first==64
    frames.close()
    assert freed==[7] and opened==[b"double"]


def test_bridge_does_not_bind_radio_link(monkeypatch,api):
    from deepspace import live
    from deepspace.timeline import simulation
    def udp(*args,**kwargs):
        yield next(simulation())
    monkeypatch.setattr(live,"udp_frames",udp)
    link = RadioLink()
    frames = open_live({"name":"SDRBridge","bridge":{}},Event(),None,radio=link)
    next(frames)
    with pytest.raises(RuntimeError,match="Aucun flux"):
        link.submit({"center":1.3e9})
    frames.close()
    assert not api


@pytest.mark.parametrize("center,chain,sigma,upstream,q,delta",[
    (200e6,(),1,0.,122055.02,10_000),
    (1.3e9,((7.1e9,1),),1,0.,3240.02,10_000),
    (100e6,((8.5e9,-1),),1,30.,-150.,10_000),
    (1.3e9,((9.7e9,-1),),-1,30.,122055.02,10_000),
    (200e6,(),1,0.,122055.02,1_000_000),
])
def test_pipeline_sky_and_recording(tmp_path,api,monkeypatch,center,chain,sigma,upstream,q,delta):
    """G02, G03, G13, G14. Adaptateur et pipeline complets, seul le SDR est simulé."""
    from contextlib import closing
    from dataclasses import asdict
    import numpy as np
    from deepspace.dsp import Config, FFT
    from deepspace.model import Law, RF
    from deepspace.pipeline import Pipeline
    from deepspace.station import legacy, sky
    from deepspace.storage import Reader
    count, fs = 8192, 2e6
    rf = RF(center,chain,sigma,upstream)
    profile = legacy(asdict(rf))
    expected = sky(rf,q)
    law = Law(q)
    if chain and sigma==-1:
        law = Law(table=((0,q),(1,q+2)),source="UTC",phase0=.75)
    if center==100e6:
        assert expected==8_400_000_120

    def tone(device,stream,buffers,limit,timeoutUs):
        assert device.powered and device.owner==get_ident()
        t = (device.read_count*count+np.arange(count))/fs
        # Le ciel reste fixe. Seule la FI réellement obtenue déplace la porteuse.
        cycles = law.evaluate(t)[1]-t*sigma*(device.center-center)
        buffers[0][:count] = .125*np.exp(2j*np.pi*cycles)
        device.read_count += 1
        return SimpleNamespace(ret=count,flags=0,timeNs=0)

    original = Driver.__init__
    def start_at(device):
        original(device)
        device.center = center
    monkeypatch.setattr(Driver,"__init__",start_at)
    monkeypatch.setattr(Driver,"readStream",tone)
    link = RadioLink()
    cfg = Config(law,10,FFT(1024),FFT(128))
    pipe = Pipeline(cfg,rf=rf)
    pipe.station = profile
    plan = source()
    plan["soapy"]["settings"] = {}
    ready, proceed = Event(), Event()

    def controlled():
        with closing(open_live(plan,pipe.stop,pipe.report,radio=link)) as stream:
            yield next(stream)
            ready.set()
            if not proceed.wait(5):
                raise TimeoutError("Commande factice non arrivée")
            yield next(stream)
            yield next(stream)

    path = tmp_path/"capture"
    pipe.record(path,"AB",context=dict(station=profile,rf=asdict(rf),provenance="simulation"))
    pipe.start(controlled(), live=True)
    try:
        assert ready.wait(5), pipe.error
        assert link.poll()[0]["effective"]["center"]==center
        assert not api[0].writes
        link.submit({"center":center+delta})
        proceed.set()
        assert pipe.done.wait(5)
    finally:
        proceed.set()
        pipe.close()
    assert pipe.error is None, list(pipe.log)
    ack, = link.poll()
    actual = center+delta+.25
    assert len(api)==1 and api[0].closed and api[0].writes==[(1,0,center+delta)]
    assert ack["effective"]["center"]==actual and ack["first"]==count*2
    assert pipe.revision==1 and pipe.rf.center==actual
    assert pipe.rf.sigma==sigma and pipe.rf.chain==chain and pipe.rf.upstream==upstream
    for t in (0.,.125,.75):
        previous = float(law.evaluate(t)[0])
        current = float(pipe.cfg.law.evaluate(t)[0])
        assert current==pytest.approx(previous-sigma*(delta+.25),abs=1e-8)
        assert abs(sky(pipe.rf,current)-sky(rf,previous))<1e-6
    assert pipe.cfg.law.phase0==law.phase0 and pipe.cfg.law.source==law.source
    before, = pipe.previous
    assert before.row.acquisition.rf==rf and before.span[1]<=count
    assert before.parameters()["f_B_hz"]==0.
    if delta>500_000:
        assert pipe.reason=="Hors bande" and pipe.product is None
    else:
        assert pipe.product.row.acquisition.rf==pipe.rf
        assert pipe.product.span[0]>=count*2 and pipe.product.row.segment!=before.row.segment
        assert pipe.product.parameters()["f_B_hz"]==0.
    reader = Reader(path)
    event, = [e for e in reader.events if e["type"]=="radio_transition"]
    assert event["sample"]==str(count*2) and event["rf"]["center"]==actual
    assert event["transition"]["old"]["center"]==center
    assert event["transition"]["new"]["center"]==actual
    assert event["transition"]["transient_iq"]==count
    first, after = reader.frames("A")
    assert first.center==center and first.count==count and after.first==2*count and after.count==2*count
    assert first.segment!=after.segment and after.meta["rf_revision"]==ack["revision"]
    assert after.meta["segment_rf"]["sigma"]==sigma and after.meta["segment_rf"]["upstream"]==upstream
    assert tuple(map(tuple,after.meta["segment_rf"]["chain"]))==chain
    assert after.meta["station_profile"]==profile and after.meta["center_hz_requested"]==center+delta
    assert after.meta["effective"]["center"]==actual and after.meta["pc_anchor"]==after.first
    assert after.meta["time"]["time_domain"]=="unknown"
    products = list(reader.frames("B"))
    assert products[0].meta["input_center_hz"]==center
    if delta<=500_000:
        assert products[-1].meta["input_center_hz"]==actual
        assert products[-1].meta["segment_rf"]==after.meta["segment_rf"]


def test_live_console_at_137mhz(api,desktop,tmp_path,monkeypatch):
    """Régression du poste à 2 Méch/s, par le chemin du propriétaire Soapy."""
    from time import sleep
    from PyQt5 import QtCore as C
    from deepspace.gui import Observatory
    import numpy as np
    import sys
    app=desktop[0]
    original=Driver.__init__
    def start(device):
        original(device)
        device.center=137e6
        device.agc=False
    def tune(device,*args):
        device.writes.append(args)
        device.center=args[-1]
    def receive(device,stream,buffers,count,timeoutUs):
        assert device.powered and device.owner==get_ident()
        size=40000
        sleep(.020)
        device.read_count+=1
        if overflow.is_set():
            overflow.clear()
            return SimpleNamespace(ret=-4,flags=0,timeNs=0)
        buffers[0][:size]=(rng.normal(size=size)+1j*rng.normal(size=size))*.03
        return SimpleNamespace(ret=size,flags=0,timeNs=0)
    overflow=Event()
    rng=np.random.default_rng(42)
    monkeypatch.setattr(Driver,"__init__",start)
    monkeypatch.setattr(Driver,"setFrequency",tune)
    monkeypatch.setattr(Driver,"readStream",receive)
    monkeypatch.setattr(Driver,"getBandwidth",lambda self,*args:8e6)
    w=Observatory(tmp_path)
    w.show()
    try:
        # L’actualisation doit fonctionner même sans le formulaire réseau.
        monkeypatch.setitem(sys.modules,"deepspace.sources_ui",None)
        w.start_live(source())
        wait_until(app,lambda:w.pipe.product and w.ranges)
        w.tick()
        w.status()
        assert w.pipe.last.fs==2e6 and w.cfg.factor==1000
        assert w.margin=="999 kHz" and "B utile" in w.indicators[0].text()
        assert not any("sources_ui" in str(line) for line in w.pipe.log)
        a,b=w.vfo.values()
        assert a.value==b.value==137e6 and not a.readonly
        b.change_digit(6)
        assert "HORS BANDE" not in w.panels["B"].tag.text()
        assert "1 MHz" in w.panels["B"].tag.text()
        b.change_digit(11)
        QtTest.QTest.keyClick(b,C.Qt.Key_Up)
        assert not w.gesture and b.value==137e6 and "hors bande" in w.notice.text()
        b.change_digit(0)
        assert a.value==137e6 and not api[0].writes
        # Le pas de 10 kHz tient dans A et ne demande aucune confirmation.
        a.change_digit(4)
        QtTest.QTest.keyClick(a,C.Qt.Key_Up)
        wait_until(app,lambda:w.waiting is None and w.rf.center==137010000)
        assert a.value==137010000 and b.value==137e6
        assert w.cfg.law.q==-10000
        QtTest.QTest.keyClick(a,C.Qt.Key_Down)
        wait_until(app,lambda:w.waiting is None and w.rf.center==137e6)
        assert a.value==b.value==137e6 and w.cfg.law.q==0
        assert api[0].writes==[(1,0,137010000),(1,0,137e6)]
        api[0].writes.clear()
        # Le pas de 1 MHz ferait sortir B. En exploration, A part directement.
        a.change_digit(6)
        QtTest.QTest.keyClick(a,C.Qt.Key_Up)
        wait_until(app,lambda:w.waiting is None and w.rf.center==138e6 and a.value==b.value==138e6)
        assert not w.findChild(W.QAbstractButton,"applyChange")
        assert b.value==138e6 and w.cfg.law.q==0 and w.pipe.keep_sky
        assert api[0].writes==[(1,0,138e6)]
        w.health_panel()
        assert w.panels["A"].avoid.isEnabled() and w.shift_iq.isEnabled()
        w.shift_iq.click()
        assert not w.inspectors[w.clock_panel].isVisible()
        assert w.waiting or len(api[0].writes)==2
        wait_until(app,lambda:w.waiting is None and a.value==138010000)
        assert b.value==138e6 and w.cfg.law.q==-10000
        b.adjust(1)
        wait_until(app,lambda:w.cfg.law.q==-9999)
        QtTest.QTest.qWait(260)
        assert b.value==138000001 and len(api[0].writes)==2
        w.health_panel()
        wait_until(app,lambda:w.pipe.product and w.pipe.product.row.acquisition.cfg==w.cfg)
        w.analyse_iq.click()
        wait_until(app,lambda:not w.jobs)
        assert "A avant correction" in w.diagnostic.toPlainText()
        assert w.pipe.counts["unknown_loss"]==0 and not w.pipe.error
        overflow.set()
        wait_until(app,lambda:w.pipe.counts["unknown_loss"]==1)
        w.status()
        assert "Ruptures IQ" in w.indicators[2].toolTip()
        assert "durée inconnue  1" in w.counters.toPlainText()
        assert w.pipe.timeline.stats["missing"]==0
    finally:
        w.close()
        wait_until(app,lambda:not w.isVisible())
        assert w.pipe.done.is_set() and len(api)==1 and api[0].closed



@pytest.mark.parametrize("effective",[135_900_000,135_900_000.25],ids=["exact","arrondi"])
def test_live_console_recenters_b_after_readback(api,desktop,tmp_path,monkeypatch,effective):
    """A à 136,9 MHz, B à 137 MHz. Un cran de −1 MHz doit recentrer B sur la FI relue."""
    from time import sleep
    from PyQt5 import QtCore as C
    from deepspace.gui import Observatory

    app = desktop[0]
    sent, confirm = Event(), Event()
    original = Driver.__init__

    def start(device):
        original(device)
        device.center = 136_900_000
        device.agc = False

    def tune(device,*args):
        assert device.owner==get_ident()
        device.writes.append(args)
        sent.set()
        if not confirm.wait(4):
            raise RuntimeError("Réponse simulée non débloquée")
        device.center = effective

    def receive(device,stream,buffers,count,timeoutUs):
        assert device.powered and device.owner==get_ident()
        sleep(.020)
        buffers[0][:40000] = .05+.03j
        return SimpleNamespace(ret=40000,flags=0,timeNs=0)

    monkeypatch.setattr(Driver,"__init__",start)
    monkeypatch.setattr(Driver,"setFrequency",tune)
    monkeypatch.setattr(Driver,"readStream",receive)
    w = Observatory(tmp_path)
    w.show()
    try:
        w.start_live(source())
        wait_until(app,lambda:w.pipe.last and w.ranges)
        a,b = w.vfo.values()
        assert a.value==b.value==136_900_000
        assert w.pipe.last.fs==2_000_000 and w.pipe.last.meta["bandwidth_hz"]==1_536_000
        assert w.pipe.keep_sky and not w.pipe.recording
        b.change_digit(5)
        QtTest.QTest.keyClick(b,C.Qt.Key_Up)
        wait_until(app,lambda:b.value==137_000_000 and w.epoch_q()==100_000)
        assert not api[0].writes and a.value==136_900_000
        a.change_digit(6)
        QtTest.QTest.keyClick(a,C.Qt.Key_Down)
        wait_until(app,lambda:sent.is_set())
        assert sent.is_set() and w.waiting
        assert not w.findChild(W.QAbstractButton,"applyChange")
        assert api[0].writes==[(1,0,135_900_000)]
        assert w.rf.center==136_900_000 and b.value==137_000_000 and w.epoch_q()==100_000

        confirm.set()
        wait_until(app,lambda:w.waiting is None and a.value==b.value==effective)
        assert w.rf.center==w.pipe.last.center==effective
        assert w.cfg.law.q==w.epoch_q()==0 and w.pipe.keep_sky
        assert not w.findChild(W.QAbstractButton,"applyChange")
        wait_until(app,lambda:w.pipe.product and w.pipe.product.row.acquisition.rf.center==effective)
        assert w.pipe.product.row.q==0 and not w.pipe.reason and not w.pipe.error
        assert api[0].writes==[(1,0,135_900_000)]
    finally:
        confirm.set()
        w.close()
        wait_until(app,lambda:not w.isVisible())
        assert w.pipe.done.is_set() and len(api)==1 and api[0].closed
