"""AC05 · réduction reproductible à point fixé, sans acquisition de pic."""
from hashlib import sha256
from pathlib import Path
import numpy as np
from .dsp import FFT,Law
from .scenario import narrow
from .storage import publish

LAWS={"corrected":Law(120,.02),"fixed_120hz":Law(120),
      "wrong_minus_0.02":Law(120,-.02),"noise_only":Law(120,.02)}


def run():
    fft=FFT(4000,"boxcar")
    freq=fft.grid(2000)[0]
    zero=2000
    halves=np.zeros((2,4000))
    sums={key:np.zeros_like(freq) for key in LAWS}
    convergence={k:[] for k in LAWS}
    digest=sha256()
    results=[]
    for i,(frame,noise) in enumerate(narrow()):
        digest.update(frame.iq)
        t=(frame.first+np.arange(frame.count))/frame.fs
        m=40*(i+1)
        record={"minutes":m/30}
        for key,law in LAWS.items():
            raw=noise if key=="noise_only" else frame.iq
            aligned=law.mix(raw,t).reshape(-1,4000)
            p=fft.power(aligned,2000)*2000
            if key=="corrected":
                if i==0:
                    first_rank=int(1+np.sum(p[0]>p[0,zero]))
                halves[i//45]+=p.sum(axis=0)
            z=(sums[key][zero]+p[:,zero].cumsum()-np.arange(m-39,m+1))/np.sqrt(np.arange(m-39,m+1))
            convergence[key].extend(z.tolist())
            sums[key]+=p.sum(axis=0)
            mean=sums[key]/m
            record[key]=dict(rank=int(1+np.sum(mean>mean[zero])),P_rel=float(mean[zero]),
                             Z_local=float(z[-1]),argmax_hz=float(freq[mean.argmax()]))
        if m in (120,600,1800,3600):
            results.append(record)
    return dict(seed=20261226,sha256=digest.hexdigest(),first_rank=first_rank,
                results=results,halves_peak_hz=freq[halves.argmax(axis=1)].tolist(),
                cn0_expected_db_hz=-8+10*np.log10(.5),frames=m),dict(
                    frequency_hz=freq,seconds=np.arange(1,m+1)*2,
                    **{k:v/m for k,v in sums.items()},**{"z_"+k:v for k,v in convergence.items()})


if __name__=="__main__":
    result,data=run()
    Path("proof").mkdir(exist_ok=True)
    publish(Path("proof/ac05.json"),result)
    np.savez_compressed("proof/ac05.npz",**data)
    print(result)
