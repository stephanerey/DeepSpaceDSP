"""PS02. Independent time grid, clock provenance and masked SIGPROC excerpts."""
from dataclasses import replace
from datetime import datetime
import hashlib
import json

import numpy as np
import pytest

from deepspace.filterbank import Series, channelize, channelize_series, read_fil, write_fil
from deepspace.model import Frame, RF


@pytest.fixture
def iq():
    time = dict(time_domain="utc_qualified",sample_anchor="100",utc="2026-01-02T03:04:05Z",
                clock_revision=1,uncertainty_s=.0002)
    indices = np.arange(16*6+5)
    x = .5*np.exp(2j*np.pi*indices/8)
    return Frame(x,100,16000,1.42e9,origin=100,meta={"time":time,"site":"A"})


def test_partial_gap_and_masked_channel_on_the_same_grid(tmp_path,iq):
    plan = RF(iq.center,sigma=-1)
    continuous = channelize(iq,8,2,plan)
    # Ten missing IQ contaminate two consecutive rows. The stream resumes off-grid.
    frames = [iq.slice(a,b) for a,b in ((100,109),(109,125),(135,137),(137,159),(159,201))]
    result = channelize_series(frames,8,2,plan,mask_channels=[2])
    assert result.power.shape == (6,8)
    assert result.meta["gaps_iq"] == [["125","135"]]
    assert result.meta["extra_iq"] == 5 and result.meta["source_end_exclusive"] == "196"
    assert result.meta["site"] == "A" and result.meta["time_domain"] == "utc_qualified"
    assert result.meta["clock_revision"] == 1 and result.meta["uncertainty_s"] == .0002
    assert result.dt_s == .001 and result.start_s == 7.5/16000
    t0 = datetime.fromisoformat(iq.meta["time"]["utc"]).timestamp()
    assert abs((result.mjd-40587)*86400 - t0 - result.start_s) < 2e-6
    keep = [0,3,4,5]
    np.testing.assert_array_equal(result.power[keep],continuous.power[keep])
    assert not result.power[1:3].any() and not result.weights[1:3].any()
    assert not result.weights[:,2].any() and result.weights.sum() == 28
    assert result.frequency_mhz[result.power[3].argmax()] == pytest.approx(1419.998)
    path = write_fil(tmp_path/"gap.fil",result)
    back = read_fil(path)
    assert back.meta["site"] == "A" and back.meta["uncertainty_s"] == .0002
    assert back.meta["time_domain"] == "utc_qualified" and back.mjd == result.mjd
    assert back.meta["sigproc"]["foff"] < 0
    np.testing.assert_array_equal(back.weights,result.weights)
    sample = back.slice(3,5)
    assert sample.meta["source_start"] == "148" and sample.meta["source_end_exclusive"] == "180"
    assert sample.meta["sigproc"]["tstart"] == sample.mjd == back.mjd+.003/86400
    assert back.meta["sigproc"]["tstart"] == back.mjd


def test_no_implicit_assumption_about_time_or_masks(tmp_path,iq):
    series = channelize(iq,8,2)
    path = write_fil(tmp_path/"external.fil",series)
    path.with_suffix(".fil.weights.npz").unlink()
    imported = read_fil(path)
    assert imported.mjd == series.mjd and imported.meta["time_domain"] == "file_utc"
    assert not imported.meta["weights_provided"] and "site" not in imported.meta
    untimed = channelize(replace(iq,meta={}),8,2)
    assert untimed.mjd is None and untimed.meta["time_domain"] == "relative"
    masked = untimed.masked(channels=[1,3],gaps=[(2,5)])
    assert masked.weights.sum() == 18 and np.all(untimed.weights == 1)
    assert np.shares_memory(masked.power,untimed.power)
    for kwargs in ({"channels":[-1]},{"gaps":[(3,3)]},{"gaps":[(3,7)]}):
        with pytest.raises(ValueError):
            untimed.masked(**kwargs)


def test_clock_break_or_gain_change_with_a_partial_fft(iq):
    a,b = iq.slice(100,111),iq.slice(111,iq.end)
    time = dict(b.meta["time"],clock_revision=2)
    for invalid in (replace(b,gain=2.),replace(b,meta=dict(b.meta,site="B")),
                    replace(b,meta=dict(b.meta,time=time)),replace(b,first=110)):
        with pytest.raises(ValueError):
            channelize_series([a,invalid],8,2)


def test_reject_foreign_weight_shape(tmp_path):
    series = Series(np.ones((8,4)),1.,[1300.,1350.,1400.,1450.],.001)
    path = write_fil(tmp_path/"profile.fil",series)
    # Even a valid file digest cannot make a one-row mask stand for eight rows.
    np.savez(path.with_suffix(".fil.weights.npz"),weights=np.ones((1,4)),start_s=0.,
             sha256=hashlib.sha256(path.read_bytes()).hexdigest(),meta=json.dumps({}))
    with pytest.raises(ValueError,match="dimensions"):
        read_fil(path)


def test_invalid_export_is_rejected_before_publication(tmp_path):
    series = Series(np.ones((3,4)),1.,[1300.,1350.,1400.,1450.],.001)
    for invalid in (replace(series,frequency_mhz=[1300.,1350.,1400.,1451.]),
                    replace(series,power=np.full((3,4),1.e50)),
                    replace(series,meta={"sigproc":{"pulsarcentric":1}})):
        with pytest.raises(ValueError):
            write_fil(tmp_path/"invalid.fil",invalid)
    assert not list(tmp_path.iterdir())
