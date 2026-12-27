import json
from pathlib import Path
import numpy as np
from deepspace.reference import run,LAWS
from deepspace.dsp import FFT


def test_ac05():
    ref=json.loads(Path("docs/verification/REFERENCE_DSN.json").read_text())
    d,data=run()
    assert d['first_rank']==3796
    assert d['halves_peak_hz']==[0,0]
    assert d['results'][-1]['corrected']['argmax_hz']==0
    for v,w in zip(d['results'],ref['results'],strict=True):
        assert v["minutes"]==w["minutes"]
        for k in LAWS:
            assert abs(v[k]['Z_local']-w[k]['Z_local'])<=.05
    print("AC05",d["results"][-1],d["halves_peak_hz"])
    for k,refkey in [('corrected','corrected'),('fixed_120hz','fixed')]:
        idx=np.searchsorted(data["frequency_hz"],ref["curve"]["frequency_hz"])
        assert np.allclose(data[k][idx],ref["curve"][refkey],rtol=1e-6)


def test_half_bin():
    z=np.exp(2j*np.pi*.25*np.arange(4000)/2000)
    p=FFT(4000,'boxcar').power(z,2000)*.5
    assert abs(p.sum()-1)<1e-12
    assert np.allclose(p[2000:2002],(2/np.pi)**2,rtol=1e-6)
    print("AC05 demi-bin",p[2000],p[2001],10*np.log10(p[2000]))
