"""Known-pulsar PS01..05 and the complete 4096-turn AC12 injection."""
from dataclasses import replace
from pathlib import Path
import struct

import numpy as np
import pytest

from deepspace.filterbank import Series, ChannelBank, channelize, write_fil, read_fil
from deepspace.model import Frame, RF
from deepspace.pulsar import Model, delays, dedisperse, fold, refine_period, run_ac12
from deepspace.storage import publish


def test_model_validity():
    m = Model(.5,26,phase0=.25,frame="topocentric",name="simulation",position="test",
              site="Site A",epoch_mjd=61000.,valid_mjd=(61000.,61001.),provenance="test")
    assert np.allclose(m.rotations([0,.5,1.],mjd=61000.,site="Site A"),[.25,1.25,2.25])
    drift = replace(m,pdot=1e-6)
    assert drift.rotations(100.,mjd=61000.,site="Site A") == pytest.approx(
        .25+np.log1p(1e-6*100/.5)/1e-6)
    for date,site in [(None,"Site A"),(61000.,"Site B"),(61001.,"Site A")]:
        with pytest.raises(ValueError):
            m.rotations(0.,mjd=date,site=site)
    with pytest.raises(ValueError):
        replace(m,frame="barycentric")
    with pytest.raises(ValueError):
        replace(m,epoch_mjd=None)
    relative = Model(.5,26)
    assert relative.frame == "relative"
    assert relative.rotations(2.5) == 5
    with pytest.raises(ValueError):
        fold(Series(np.ones((100,2)),1.,[1300,1500],.001),None)


def test_power_channelizer_before_ddc():
    fs, n = 256000, 256
    t = np.arange(256*13)/fs
    f = Frame(.5*np.exp(2j*np.pi*5000*t),0,fs,1.42e9)
    s = channelize(f,channels=n,average=2,rf=RF(f.center,sigma=-1))
    assert s.dt_s == .002 and s.start_s == pytest.approx(511/(2*fs))
    assert s.frequency_mhz[s.power[0].argmax()] == pytest.approx(1419.995)
    assert np.allclose(s.power.sum(axis=1),.25)
    bank = ChannelBank(n,2,RF(f.center,sigma=-1))
    outputs = [bank.push(f.slice(i,min(i+121,f.end))) for i in range(0,f.end,121)]
    assert np.array_equal(np.concatenate([v.power for v in outputs if v is not None]),s.power)
    assert bank.push(replace(f,first=f.end+2,iq=f.iq[:256])) is None
    assert bank.breaks == [(f.end,f.end+2)]
    with pytest.raises(ValueError):
        channelize(replace(f,stream="B"))


def test_sigproc_descending_axis_and_masks(tmp_path):
    power = np.arange(128,dtype=np.float32).reshape(16,8)
    weights = np.ones_like(power)
    weights[1,:] = 0
    weights[:,3] = 0
    s = Series(power,weights,1500.-np.arange(8),.001,12.,60000.25,"demo")
    path = write_fil(tmp_path/"observation.fil",s)
    restored = read_fil(path)
    assert np.array_equal(restored.frequency_mhz,s.frequency_mhz)
    assert np.array_equal(restored.power,power)
    assert np.array_equal(restored.weights,weights)
    assert restored.dt_s == .001 and restored.mjd == 60000.25
    assert restored.start_s == 12. and restored.meta["sigproc"]["foff"] == -1.
    del restored
    with path.open("r+b") as file:
        file.seek(-4,2)
        file.write(struct.pack("<f",1024.))
    with pytest.raises(ValueError,match="Masque"):
        read_fil(path)


def test_external_header(tmp_path):
    def tag(key):
        return struct.pack("<i",len(key))+key.encode("ascii")
    header = tag("HEADER_START")
    for key,v in [("data_type",1),("nbits",8),("nchans",4),("nifs",1),
                  ("fch1",1300.),("foff",12.5),("tsamp",.001)]:
        header += tag(key)+struct.pack("<i" if type(v) is int else "<d",v)
    target = tmp_path/"external.fil"
    data = header+tag("HEADER_END")+bytes(range(24))
    target.write_bytes(data)
    s = read_fil(target)
    assert s.mjd is None and not s.meta["weights_provided"]
    assert s.frequency_mhz[-1] == 1337.5 and s.power[4,3] == 19
    del s
    target.write_bytes(data[:-1])
    with pytest.raises(ValueError):
        read_fil(target)


def test_dedispersion_edges_and_refinement():
    f = np.array([1500.,1300.])
    shifts = np.round(delays(f,26)*1000).astype(int)
    assert np.array_equal(shifts,[0,16])
    t = np.arange(20000)[:,None]
    powers = 1.+((t-shifts)%100 == 12)
    s = Series(powers,1.,f,.001)
    aligned = dedisperse(s,26)
    assert np.array_equal(aligned.power[:-16,0], aligned.power[:-16,1])
    assert np.all(aligned.weights[-16:,1]==0)
    assert np.all(s.weights[-16:,1]==1) and s.power[28,1] == 2.
    with pytest.raises(ValueError):
        dedisperse(aligned,26)
    model = Model(.1,26)
    assert np.nanmax(fold(s,model,100,10)["profile"]) == 2.
    assert np.nanmax(fold(s,model,100,10,False)["profile"]) < 2.
    best,scores,check = refine_period(s,model,[.0999,.1,.1001],10000,bins=100)
    assert scores.argmax() == 1 and best == model
    assert np.nanargmax(check["profile"]) == 12
    with pytest.raises(ValueError):
        refine_period(s,model,[.1],len(t))


def test_full_ac12():
    report, data = run_ac12()
    out = Path("proof")
    out.mkdir(exist_ok=True)
    publish(out/"ac12.json",report)
    np.savez(out/"ac12.npz",**data)
    print("AC12",report)
    assert report["rows"] == int(np.ceil(.71452*4096*1000))
    assert report["ideal_lag_before_ms"] == pytest.approx(report["max_delay_ms"],abs=.001)
    assert report["ideal_lag_after_ms"] <= 1.
    assert report["masked_channels"] == [73]
    assert np.isnan(data["phase_frequency"][73]).all()
    assert data["phase_frequency"].shape == (256,256)
    assert np.array_equal(data["gap_s"],[1200.,1201.])
    assert np.argmin(data["time_coverage"]) == int(1200.*32/(.71452*4096))
    assert np.ptp(report["halves_peak_bins"]) <= 1
    assert np.ptp(report["subband_peak_bins"]) <= 1
    assert report["peak"] > report["raw_peak"]
    assert report["measured_shift_ms"] == pytest.approx(-20.48,abs=1.)
    assert report["reference_l2"] <= 1e-6
    assert np.array_equal(data["two_turns"][:256],data["profile"])
