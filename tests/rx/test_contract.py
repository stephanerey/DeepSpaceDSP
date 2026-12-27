import json
from pathlib import Path
import numpy as np
import pytest
from deepspace.model import Frame, RF, Law, index


def test_contract():
    path = Path("docs/examples/cas_01")
    spec = json.loads((path/"session.json").read_text())
    d = spec["segments"][0]["example_frame"]
    i = index(d["first_sample"])
    x = np.fromfile(path/"A-0001.sigmf-data", "<c8")
    a = Frame(x,i,d["fs_num"],100e6,i)
    assert a.first == 9007199254740993 and a.count==4000
    assert a.slice(i+1,i+5).t0 == 1/2000
    assert a.describe()["first_sample"]==str(i)
    assert a.describe()["time"]["utc"] is None
    assert RF(a.center,((8300e6,1),)).sky(0,500)==8400000500
    with pytest.raises(ValueError):
        a.iq[0]=0
    for bad in [float(i),-1,"1e2",None]:
        with pytest.raises(ValueError):
            index(bad)
    for args in [(x,0.,1),(x,0,0),(x.real,0,1),(x[:0],0,1)]:
        with pytest.raises(ValueError):
            Frame(*args)
    with pytest.raises(ValueError):
        Law.utc([],None)
    with pytest.raises(ValueError):
        Law(table=((0,10),(0,12)))
    assert np.allclose(Law(500).mix(x,np.arange(a.count)/a.fs),.5)
