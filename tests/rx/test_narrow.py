import hashlib
import numpy as np
from deepspace.scenario import narrow
from deepspace.dsp import Channel, Law, Windows, FFT
from deepspace.storage import Writer,Reader


def test_ac01_two_hours(tmp_path):
    a,b=tmp_path/"whole",tmp_path/"parts"
    digest=hashlib.sha256()
    with Writer(a,{} ) as one, Writer(b,{},144001*8) as many:
        for f,_ in narrow():
            digest.update(f.iq)
            one.write(f)
            many.write(f)
    def reduce(path,parts,block):
        c=Channel(1,Law(120,.02))
        w=Windows(FFT(4000,'boxcar'),law=c.law)
        r=Reader(path)
        assert len(r.parts)==parts
        total=np.zeros(4000)
        times=[]
        for f in r.frames(block=block):
            for row in w.feed(c.push(f)):
                total+=row.psd
                times.append((row.start,row.stop,row.t0,row.t1))
        return total,row.hz,times
    p,h,t=reduce(a,1,64000)
    q,j,u=reduce(b,100,31579)
    err=np.linalg.norm(p-q)/np.linalg.norm(p)
    print("AC01 7200s IQ SHA256",digest.hexdigest(),"n",len(t),"L2",err)
    assert t==u and len(t)==3600 and np.array_equal(h,j) and err<=1e-6
