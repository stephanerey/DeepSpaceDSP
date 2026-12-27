from dataclasses import replace
import json
import socket
from threading import Event, Thread

import numpy as np
import pytest

from deepspace.adapters import udp_frames
from deepspace.dsp import Channel, Config, Engine, FFT, Frame, Law, prepare
from deepspace.observing import clock_summary
from deepspace.pipeline import Pipeline
from deepspace.products import plan, spectrum
from deepspace.storage import Reader, Writer
from deepspace.telemetry import references
from deepspace.timeline import simulation


def test_products(tmp_path):
    cfg = Config(b=FFT(200))
    pipe = Pipeline(cfg)
    pipe.record(tmp_path, "AFBS", dict(provenance="simulation"))
    pipe.start(simulation(seconds=2))
    assert pipe.done.wait(10) and not pipe.error, pipe.error
    r = Reader(tmp_path)
    assert {p["product"] for p in r.parts}=={"A","F","B"}
    x = r.extract(0,40000)
    iq = Frame(x,0,20000)
    for name,law in [("F",Law(3120)),("B",cfg.law)]:
        expected = Channel(10,law).push(iq)
        found = next(r.frames(name))
        assert found.first==expected.first and found.meta["law"]["slope"]==law.slope
        np.testing.assert_array_equal(found.iq, expected.iq.astype("complex64"))
    aa,bb,_ = Engine(cfg).process(iq)
    for name,rows in [("A",aa),("B",bb)]:
        saved = [e for e in r.events if e["type"]=="spectrum" and e["product"]==name]
        assert len(rows)==len(saved)>0
        for e,row in zip(saved,rows,strict=True):
            hz,psd = spectrum(r.path,e)
            assert int(e["sample"])==row.start and e["t0"]==row.t0
            np.testing.assert_allclose(hz,row.hz,atol=1e-8)
            np.testing.assert_allclose(psd,row.psd,rtol=1e-6,atol=1e-15)
    with pytest.raises(ValueError):
        spectrum(r.path,dict(e,sha256="0"*64))
    print("I01",[(part["product"],part["count"]) for part in r.parts],len(aa),len(bb))


def test_fixed_survives_expiry(tmp_path):
    pipe = Pipeline(Config(Law(3120,2,valid_until=1)))
    pipe.record(tmp_path, "FB")
    pipe.start(simulation(seconds=2))
    assert pipe.done.wait(10) and not pipe.error
    r = Reader(tmp_path)
    fixed = next(r.frames("F"))
    assert fixed.count > next(r.frames("B")).count*2 and pipe.reason
    assert fixed.meta["input_center_hz"]==100e6
    expected = Channel(10,Law(3120)).push(Frame(np.concatenate(
        [f.iq for f in simulation(seconds=2)]),0,20000))
    np.testing.assert_array_equal(fixed.iq,expected.iq.astype("complex64"))


def test_profile():
    cfg=Config(factor=1000)
    stats=plan(cfg,2e6,"AB",254_000_000_000,28800,True)
    assert stats["enough"] and stats["required"]==253946880000
    assert plan(cfg,2e6,"FBS",1)["warning"]
    assert not plan(cfg,2e6,"AFBS",100)["enough"]
    with pytest.raises(ValueError):
        plan(cfg,2e6,"S",0)


def test_reference_no_inference(tmp_path):
    f=Frame(np.ones(1000,complex),0,1000,meta={"time":{"time_domain":"device_relative"}})
    for journal in ([],references("docs/examples/ReferenceEvent.json")):
        path=tmp_path/str(len(journal))
        with Writer(path,{"source":{"reference_events":journal}}) as w:
            w.write(f)
        r=Reader(path)
        message=clock_summary(next(r.frames()),r.context["source"]["reference_events"])
        assert "Phase RF · inconnue" in message and "Stabilité OL · inconnue" in message
        assert "UTC · non qualifiée" in message and ("holdover" in message)==bool(journal)


def test_dc_and_band():
    x = Frame(np.ones(2000,complex)*.4,0,2000)
    out, quality = prepare(x, Config(Law(),1,dc=True,balance=True))
    assert quality["dc_protected"] and quality["iq_alert"]
    np.testing.assert_array_equal(out,x.iq)
    assert Engine(Config(Law(),1,dc=True)).process(x)[1][0].psd[500]>0
    f=replace(x,iq=.25+.1*np.exp(2j*np.pi*np.arange(2000)*.1))
    out,quality=prepare(f,Config(Law(200),1,dc=True))
    assert abs(out.mean())<1.e-12 and not quality["dc_protected"]
    law=Law(table=((0.,0.),(.4,1100.),(1.,0.)))
    assert Engine(Config(law,10)).process(x)[2] is None
    t=np.arange(2000)*np.pi*.1
    bad=replace(x,iq=.5*np.cos(t)+.25j*np.sin(t))
    out,quality=prepare(bad,Config(Law(100),1,balance=True))
    assert quality["ratio_iq"]==pytest.approx(2)
    assert out.real.std()==pytest.approx(out.imag.std())


@pytest.mark.parametrize("encoding", [1,2])
def test_local_socket_profile(encoding):
    """Serveur synthétique TCP et UDP sur la boucle locale, sans récepteur."""
    from test_adapters import packet
    fmt="ci16_le" if encoding==1 else "cf32_le"
    stop=Event()
    messages=[]
    errors=[]
    with socket.socket() as server:
        server.settimeout(4)
        server.bind(("127.0.0.1",0))
        server.listen(1)
        def run():
            try:
                client,_=server.accept()
                with client,client.makefile("rb") as lines,socket.socket(type=socket.SOCK_DGRAM) as udp:
                    for raw in lines:
                        req=json.loads(raw)
                        method=req["method"]
                        messages.append(method)
                        res={"hello":dict(role="read",run_id="sim",heartbeat_interval_s=1),
                             "subscribe":dict(profile_id="P",profile_revision=9,wire_stream_id=42,
                                              subscription_id="sub",effective={"sample_format":fmt}),
                             "heartbeat":{},"unsubscribe":{},"goodbye":{}}[method]
                        client.sendall(json.dumps(dict(request_id=req["request_id"],ok=True,
                                                       result=res)).encode()+b"\n")
                        if method=="subscribe":
                            assert req["params"]["profile_id"]=="P"
                            udp.sendto(packet(encoding),("127.0.0.1",req["params"]["port"]))
                        if method=="goodbye":
                            return
            except Exception as exc:
                errors.append(str(exc))
                stop.set()
        worker=Thread(target=run,daemon=True)
        worker.start()
        source=udp_frames(stop,port=0,subscription=dict(source_id="sim",profile_id="P",
                          profile_revision=9,port=server.getsockname()[1]))
        try:
            frame=next(source)
            assert frame.meta["profile_revision"]==9 and frame.stream=="42"
            assert frame.meta["server_run_id"]=="sim" and frame.count==2
        finally:
            source.close()
            worker.join(4)
        assert not errors and messages==["hello","subscribe","unsubscribe","goodbye"]
        print("A02",fmt,messages)
