"""Cross-check PS02 and the complete AC12 power stream with isolated sigpyproc 2.0."""
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import sys
import tempfile

import numpy as np

from deepspace.filterbank import Series, read_fil, write_fil
from deepspace.pulsar import Model, _pulse_template, dedisperse, fold

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / ".local/psref"
if not (LIB / "sigpyproc").is_dir():
    raise SystemExit("Installer la référence dans .local/psref selon docs/work/PULSAR.md")
sys.path.append(str(LIB))
for key, sub in (("MPLCONFIGDIR","mplcache"), ("NUMBA_CACHE_DIR","jit"),
                 ("XDG_CONFIG_HOME","config"), ("XDG_CACHE_HOME","cache")):
    folder = LIB / sub
    folder.mkdir(exist_ok=True)
    os.environ[key] = str(folder)
os.environ["NUMBA_NUM_THREADS"] = "2"
from astropy.utils import iers
iers.conf.auto_download = False
from sigpyproc.header import Header
from sigpyproc.io.sigproc import encode_header
from sigpyproc.readers import FilReader
from sigpyproc.kernels.folding import fold as external_fold


def check(ok, label):
    if not ok:
        raise ValueError(label)


def file_control(folder):
    # A descending SIGPROC file. MJD is a synthetic timestamp for the file test only.
    freq = 1500.-12.5*np.arange(16)
    p = np.ones((8192,16), dtype="<f4")
    p[31::128] += 1
    s = Series(p,1.,freq,1/1024,mjd=60001.25,source="simulation")
    file = write_fil(folder/"descending.fil", s)
    with FilReader(str(file)) as ref:
        header = ref.header
        check(header.nsamples == len(p) and header.tsamp == s.dt_s and header.tstart == s.mjd,
              "cadence SIGPROC")
        check(np.array_equal(header.chan_freqs, freq), "ordre SIGPROC")
        check(np.array_equal(ref.read_block(0,len(p)).data.T,p), "puissances SIGPROC")
        shifts = header.get_dmdelays(26.)
        n = len(p) - int(shifts.max())
        a = ref.read_dedisp_block(0,n,26.).data.T
        b = dedisperse(s,26.,n).power
        check(np.array_equal(a,b), "dédispersion du bloc SIGPROC")
        # Exact binary times and no dispersion: test public API with no origin adapter.
        cube = ref.fold(.125,0.,nbins=128,nints=2,nbands=2,quiet=True).data
        native = fold(s, Model(.125,0.),bins=128,subints=2)
        check(np.array_equal(cube.mean(axis=1),native["phase_time"]), "repliement natif")
    cases = []
    for bits,dt in ((8,"u1"),(16,"<u2"),(32,"<f4")):
        values = np.arange(128,dtype=dt).reshape(-1,16)
        info = dict(data_type=1, nifs=1, nbits=bits, tsamp=1/1024, tstart=60001.25,
                    nchans=16, fch1=1500., foff=-12.5, source_name="simulation",
                    barycentric=0, pulsarcentric=0, signed=0)
        source = folder / f"reference_{bits}.fil"
        source.write_bytes(encode_header(info)+values.tobytes())
        parsed = read_fil(source)
        check(np.array_equal(parsed.power,values) and parsed.mjd == s.mjd
              and parsed.dt_s == s.dt_s and np.array_equal(parsed.frequency_mhz,freq),
              "import d’un en-tête sigpyproc")
        cases.append(bits)
        del parsed
    return dict(shape=list(p.shape), external_input_bits=cases, export_float32=True,
                sample_s=s.dt_s, foff_mhz=-12.5, mjd=s.mjd, dedispersed_rows=n,
                exact_power=True, exact_dedispersion=True, native_phase_time_equal=True,
                native_peak_bins=cube.argmax(axis=2).tolist())


def _mean(values, weights):
    return np.divide(values, weights, out=np.full_like(values,np.nan), where=weights>0)


def independent_fold(record):
    """Feed the original uncorrected AC12 powers to the external folding kernel."""
    length, bins, channels = record["rows"], 256, 256
    freq = np.linspace(1300.,1500.,channels)
    header = Header(filename="synthetic.fil",data_type="filterbank",nchans=channels,
                    foff=200/255,fch1=1300.,nbits=32,tsamp=.001,tstart=60000.,nsamples=length)
    lag = header.get_dmdelays(26.,ref_freq=1500.)
    look = int(lag.max())
    # sigpyproc rounds to nearest bin. Translate that origin to left edges on the
    # exact rational time grid (25 ticks/ms and 17863 ticks/rotation).
    period, step = 17863, 25
    offset = (-(period//2)*pow(step*bins,-1,period)) % period
    roll = (offset*step*bins+period//2)//period
    template = _pulse_template(freq)
    rng = np.random.default_rng(record["seed"])
    digest = sha256()
    by_freq = np.zeros((2,channels,bins))
    by_time = np.zeros((2,32,bins))
    tail = np.empty((0,channels),dtype=np.float32)
    for sub in range(32):
        left,right = ((i*length+31)//32 for i in (sub,sub+1))
        for first in range(left,right,16384):
            stop = min(first+16384,right)
            new = np.arange(first+len(tail), min(stop+look,length))
            noise = rng.integers(0,256,(len(new),channels),dtype=np.uint8)
            power = noise.astype(np.float32)*(.3/255)+.85
            power += template[new%17863]
            power[:,73] += 20
            power = np.concatenate((tail,power))
            n = stop-first
            tail = power[n:].copy()
            digest.update(power[:n])
            # Padding supplies no power or coverage beyond the end of the observation.
            t = np.arange(first,stop+look)
            x = np.zeros((len(t),channels),dtype=np.float32)
            x[:len(power)] = power
            w = np.ones_like(x)
            w[(t>=length) | ((t>=1200000)&(t<1201000))] = 0
            w[:,73] = 0
            x *= w
            for index,buffer in enumerate((x,w)):
                counts = np.zeros(channels*bins,dtype=np.int32)
                result = np.zeros(channels*bins,dtype=np.float32)
                external_fold(buffer.ravel(),result,counts,lag,look,step,period,0.,
                              length+offset,len(t),channels,bins,1,channels,first+offset)
                aligned = np.roll(result.reshape(channels,bins),-roll,axis=1)
                by_freq[index] += aligned
                by_time[index,sub] += aligned.sum(axis=0,dtype=np.float64)
    check(digest.hexdigest()==record["input_sha256"], "empreinte de l’injection AC12")
    halves = by_time.reshape(2,2,16,bins).sum(axis=2)
    subbands = by_freq.reshape(2,2,128,bins).sum(axis=2)
    arrays = dict(profile=_mean(*by_time.sum(axis=1)), phase_time=_mean(*by_time),
                  phase_frequency=_mean(*by_freq), halves=_mean(*halves),
                  subbands=_mean(*subbands), time_weights=by_time[1],
                  frequency_weights=by_freq[1], shifts=lag)
    return arrays,offset,roll


def compare(record,reference):
    external,offset,roll = independent_fold(record)
    l2 = {}
    for key in ("profile","phase_time","phase_frequency","halves","subbands"):
        good = np.isfinite(reference[key])
        check(np.array_equal(np.isfinite(external[key]),good), "masques différents")
        expected = reference[key][good]
        l2[key] = float(np.linalg.norm(expected-external[key][good])/np.linalg.norm(expected))
    for key in ("frequency_weights","time_weights"):
        check(np.array_equal(reference[key],external[key]),"couvertures de phase différentes")
    check(np.array_equal(np.rint(reference["delay_ms"]),external["shifts"]), "retards différents")
    check(max(l2.values())<=1e-6, "écart relatif supérieur à la tolérance AC01")
    report = dict(rows=record["rows"], input_sha256=record["input_sha256"],
                  seed=record["seed"], channels=256, turns=4096, bins=256, dm=26.,
                  time_ticks_per_ms=25, ticks_per_period=17863, kernel_start_offset=offset,
                  undo_phase_bins=roll%256, exact_delays=True, exact_coverage=True,
                  mask_channels=np.flatnonzero(external["frequency_weights"].sum(1)==0).tolist(),
                  min_coverage_subint=int(external["time_weights"].sum(1).argmin()),
                  peak_bin=int(external["profile"].argmax()),
                  halves=external["halves"].argmax(axis=1).tolist(),
                  subbands=external["subbands"].argmax(axis=1).tolist(),
                  relative_l2=l2, tolerance=1e-6)
    return report, external


def main():
    proof = ROOT / "proof"
    record = json.loads((proof/"ac12.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(dir=ROOT/".local") as tmp:
        io = file_control(Path(tmp))
    with np.load(proof/"ac12.npz",allow_pickle=False) as primary:
        comparison,arrays = compare(record,primary)
    report = dict(schema="filterbank-control/1.0",provenance="simulation",
                  command="python -m tools.check_filterbank",
                  versions={"python":platform.python_version(),"numpy":np.__version__,
                            "sigpyproc":version("sigpyproc"),"numba":version("numba")},
                  io=io,ac12=comparison,pending="PRESTO, DSPSR et observation en station")
    np.savez_compressed(proof/"filterbank_control.npz",**arrays)
    text = json.dumps(report,indent=2,ensure_ascii=True,allow_nan=False)
    (proof/"filterbank_control.json").write_text(text+"\n",encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
