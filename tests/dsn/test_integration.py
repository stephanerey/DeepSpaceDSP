"""AC06 and AC08. The independent oracles use direct time-domain sums and NumPy FFT."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import tempfile

import numpy as np
import pytest

from deepspace.dsp import Config, Engine, FFT, Law, Spectrum
from deepspace.integration import integrate, reduce_session
from deepspace.scenario import narrow
from deepspace.storage import Reader, Writer, publish
from deepspace.timeline import simulation


@pytest.fixture(scope="module")
def record():
    report = {"command": "python -m pytest -q tests/dsn/test_integration.py",
              "proof": "simulation", "numpy": np.__version__}
    yield report
    if "AC06" in report and "AC08" in report and "FIR" in report:
        Path("proof").mkdir(exist_ok=True)
        publish(Path("proof/integration.json"), report)


def rows():
    return [Spectrum(np.array([-1.,0.]), np.array([x, 2*x]), 2*i, 2*i+2, i, i+1, 1., 0.)
            for i, x in enumerate([1., 3., 8., 10.])]


def test_means_and_masks():
    data = rows()
    assert np.array_equal(integrate(data, mode="instant").psd, [10, 20])
    assert np.array_equal(integrate(data, mode="sliding", size=2).psd, [9, 18])
    assert np.array_equal(integrate(data, mode="sliding", size=2,
                                   weights=[1.,1.,0.,1.]).psd, [6.5, 13])
    masked = np.array([[True,False],[True,True],[True,False],[True,False]])
    ema = integrate(data, mask=masked, mode="exponential", tau=2)
    a, b = 1-np.exp(-2/2), 1-np.exp(-1/2)
    assert ema.psd[1] == pytest.approx((2*(1-a)+16*a)*(1-b)+20*b)
    assert np.isnan(ema.psd[0]) and np.isnan(ema.m_eff[0])
    assert np.array_equal(ema.masked_fraction, [1., .25])
    assert ema.useful_s == 3 and ema.rejected_s == 1
    assert np.isnan(integrate(data, weights=np.zeros(4)).psd).all()
    assert np.isnan(integrate(data, white_noise=False).sigma).all()
    for bad in (-1, float("nan")):
        with pytest.raises(ValueError):
            integrate(data, weights=[1, 1, bad, 0])
    r = integrate(data, weights={1: .5}, chunk_s=2)
    assert np.allclose(r.sum_power, [13.,26.])
    assert np.allclose(r.sum_weight, 3.)
    assert np.allclose(r.sum_weight2, 2.5)
    assert np.allclose(r.m_eff, 9./2.5)
    assert np.allclose(r.sigma, r.psd/np.sqrt(9./2.5))
    assert np.allclose(r.chunks[1].psd, [9,18])
    assert np.allclose(r.convergence, [2,4,6.4,26/3])
    assert np.allclose(integrate(data+data).psd, [5.5, 11])
    with pytest.raises(ValueError):
        integrate(data+[replace(data[0], psd=np.array([0.,5.]))])


def test_window_identity_and_support():
    seq = [replace(s, stop=s.start+4, t1=s.t0+2) for s in rows()]
    assert integrate(seq).useful_s == 5
    assert np.isnan(integrate(seq).m_eff).all()
    result = integrate(seq, excluded=[(3,4)], chunk_s=2, chunk_overlap_s=1)
    assert result.count == 2 and result.useful_s == 3
    assert sum(c.count for c in result.chunks) == result.count
    longer = integrate(seq, chunk_s=.5)
    assert len(longer.chunks) == len(seq) and longer.useful_s == 5
    assert integrate([replace(s, radius=1) for s in rows()], excluded=[(0,2)]).count == 2


def test_ac06(record):
    seed = 261226
    n, m, fs = 4000, 1000, 2000.
    rng = np.random.default_rng(seed)
    x = (rng.standard_normal(m*n)+1j*rng.standard_normal(m*n))/np.sqrt(2)
    expected_enbw = {"boxcar": .5, "hann": .75, "blackman": .5*(.42**2+.5*(.5**2+.08**2))/.42**2}
    results = []
    for name in expected_enbw:
        for overlap in (0, n//2):
            hop = n-overlap
            frame = np.lib.stride_tricks.sliding_window_view(x, n)[::hop][:m]
            fft = FFT(n, name, overlap=overlap)
            hz, w, _, enbw = fft.grid(fs)
            assert enbw == pytest.approx(expected_enbw[name])
            assert replace(fft, pad=2).grid(fs)[3] == enbw
            psd = fft.power(frame, fs)
            integrated = psd.sum(axis=1)*fs/n
            direct = abs(frame)**2 @ (w*w/np.sum(w*w))
            parseval = np.max(abs(integrated-direct)/direct)
            assert parseval <= 1e-6 and abs(integrated.mean()-1) <= .01
            spectra = [Spectrum(hz, psd[i], i*hop, i*hop+n, i*hop/fs, (i*hop+n)/fs, enbw, 0.)
                       for i in range(m)]
            result = integrate(spectra, fft=fft)
            corr = np.dot(w[hop:], w[:overlap])/np.sum(w*w)
            expected = m/(1+2*(m-1)/m*corr**2)
            assert np.allclose(result.m_eff, expected)
            assert np.allclose(result.psd, psd.mean(0), atol=0, rtol=1e-6)
            assert result.useful_s == pytest.approx(((m-1)*hop+n)/fs)
            empirical = result.psd.var(ddof=1)*fs**2
            results.append(dict(window=name, overlap=overlap, enbw_hz=enbw,
                                power=integrated.mean(), parseval_max_relative=parseval,
                                m_eff=result.m_eff[0], useful_s=result.useful_s,
                                variance_normalised_expected=1/expected,
                                variance_normalised_observed=empirical,
                                variance_ratio=empirical*expected))
    record["AC06"] = dict(seed=seed, input_sha256=sha256(x).hexdigest(),
                          n=n, fft_count=m, sample_rate_hz=fs, runs=results)


def test_ac08(record):
    cfg = Config(Law(120, .02), 1, FFT(4000), FFT(4000, "boxcar"))
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp)
        oracle = []
        digest = sha256()
        with Writer(path/"input", dict(provenance="simulation", seed=20261226)) as writer:
            for frame, _ in narrow():
                writer.write(frame)
                digest.update(frame.iq)
                t = (frame.first + np.arange(frame.count))/2000
                mixed = frame.iq*np.exp(-2j*np.pi*(120*t+.01*t*t))
                X = np.fft.fft(mixed.reshape(-1, 4000))
                oracle.append(abs(np.fft.fftshift(X, axes=-1))**2 / (4000*2000))
        oracle = np.concatenate(oracle)
        reader = Reader(path/"input")
        assert reader.parts[0]["sha256"] == digest.hexdigest()
        cut = 7_200_000+1234
        interrupted = reduce_session(reader, cfg, path/"cache", interrupt_at=cut)
        assert not interrupted.complete and interrupted.cursor == cut
        assert interrupted.durable_cursor == 7_200_000
        assert len(interrupted.rows) == 1800
        del interrupted
        job = reduce_session(reader, cfg, path/"cache")
        assert job.complete and job.resumed_at == 7_200_000 and not job.warnings
        assert [(row.start,row.stop) for row in job.rows] == [
            (i*4000, (i+1)*4000) for i in range(3600)]
        result = job.reduce()
        assert np.array_equal(result.weights, np.ones(3600))
        assert np.array_equal(result.times, np.arange(2,7201,2))
        assert result.useful_s == 7200 and result.count == 3600
        spectrum = oracle.mean(axis=0)
        error = np.linalg.norm(result.psd-spectrum)/np.linalg.norm(spectrum)
        assert error <= 1e-6
        curve = oracle[:,2000].cumsum()/np.arange(1,3601)
        conv_error = np.linalg.norm(result.convergence-curve)/np.linalg.norm(curve)
        assert conv_error <= 1e-6
        # The excluded minute is exactly [3600,3660) seconds.
        interval = [(7200000,7320000)]
        edited = job.reduce(excluded=interval)
        assert edited.count == 3570 and edited.useful_s == 7140 and edited.rejected_s == 60
        assert edited.chunks[60].count == 0
        assert len(result.chunks) == 120
        assert np.array_equal(edited.weights, np.r_[np.ones(1800),np.zeros(30),np.ones(1770)])
        expected = np.delete(oracle, np.s_[1800:1830], axis=0).mean(axis=0)
        assert np.allclose(edited.psd, expected, rtol=1e-6, atol=0)
        weighted = job.reduce(weights={60: .25})
        assert weighted.chunks[60].weight == .25
        assert weighted.useful_s == 7200
        assert np.allclose(weighted.psd, np.average(oracle, axis=0, weights=weighted.weights),
                           rtol=1e-6, atol=0)
        assert np.array_equal(job.reduce().psd, result.psd)
        root = job.save(reader)
        job.save(reader, parent=root, excluded=interval)
        reopened = Reader(path/"input")
        original, changed = reopened.analyses()
        assert changed["parent"] == original["analysis_id"]
        assert original["weights"][1800] == 1 and changed["weights"][1800] == 0
        assert changed["excluded"] == [{"source_start":"7200000",
                                        "source_end_exclusive":"7320000","stride":1}]
        for info, answer in zip(reopened.results(), (result, edited)):
            with np.load(reopened.path/info["data"], allow_pickle=False) as arrays:
                assert np.array_equal(arrays["psd_FS_Hz"], answer.psd)
        incompatible = reduce_session(reader, replace(cfg, law=Law(120, 0.)),
                                      path/"cache", interrupt_at=1234)
        assert incompatible.id != job.id and incompatible.resumed_at == 0
        record["AC08"] = dict(seed=20261226, sha256=digest.hexdigest(), interrupted_at=str(cut),
                              restored_at=str(job.resumed_at), fft_count=result.count,
                              useful_s=result.useful_s, removed_s=edited.rejected_s,
                              edited_fft_count=edited.count, edited_useful_s=edited.useful_s,
                              spectrum_l2=error, convergence_l2=conv_error,
                              curve_every_minute=result.convergence[29::30].tolist(),
                              weighted_0Hz=weighted.psd[2000], original_0Hz=result.psd[2000],
                              excluded_0Hz=edited.psd[2000])


def test_recovery_corrupt_fir_and_partial_fft(tmp_path, record):
    config = Config(Law(3120, 2), 10, FFT(502), FFT(321, "hann", overlap=100))
    original = Engine(config)
    expected = []
    with Writer(tmp_path/"data", dict(provenance="simulation")) as writer:
        for frame in simulation(seconds=5, block=1031):
            writer.write(frame)
            expected.extend(original.process(frame)[1])
    reader = Reader(tmp_path/"data")
    cache = tmp_path/"cache"
    run = reduce_session(reader, config, cache, chunk_s=.70015, interrupt_at=45_123)
    assert run.durable_cursor == 42_009
    corrupt = cache/run.id/"00000002.npz"
    corrupt.write_bytes(corrupt.read_bytes()[:50])
    resumed = reduce_session(reader, config, cache, chunk_s=.70015)
    assert resumed.resumed_at == 28_006 and resumed.warnings
    assert [s.start for s in resumed.rows] == [s.start for s in expected]
    p = np.stack([s.psd for s in resumed.rows])
    ref = np.stack([s.psd for s in expected])
    error = np.linalg.norm(p-ref)/np.linalg.norm(ref)
    assert error <= 1e-6
    finished = reduce_session(reader, config, cache, chunk_s=.70015)
    assert finished.resumed_at == 100_000 and not finished.warnings
    assert np.array_equal(resumed.reduce().weights, finished.reduce().weights)
    record["FIR"] = dict(seed=20261226, sample_rate=20000, factor=10, fft=321, overlap=100,
                         truncated_at=str(run.durable_cursor), restored_at=str(resumed.resumed_at),
                         reused_windows=len(resumed.rows), spectrum_l2=error)
