"""Le test d'entraînement reste local et n'exige aucune donnée distante."""
from io import BytesIO

import numpy as np
import pytest

from tools import voyager as v
from deepspace.formats import encode
from deepspace.storage import Reader


def test_table_horizons():
    law = v.law_for()
    assert len(law.table) == 201
    assert law.table[0][0] == pytest.approx(-.372171)
    assert law.evaluate(0)[0] == pytest.approx(367.532, abs=.002)
    assert law.evaluate(300)[0] < 252
    assert not law.valid(1884)
    cfg = v.config()
    assert v.RATE/cfg.factor/cfg.b.n == v.FS/2**21
    assert cfg.b.window=="boxcar" and cfg.b.overlap==0


def test_training(tmp_path):
    path = v.prepare(tmp_path/"local", 300)
    result = v.measure(path)
    assert result["simulated"] and result["table"]["windows"] == 137
    assert result["table"]["peak_in_25hz"] == 0.
    assert result["table"]["center_ratio"] > 4*result["fixed"]["center_ratio"]
    assert Reader(path).context["atelier"]["simulated"]
    with pytest.raises(FileExistsError):
        v.prepare(path, 300)


def test_digital_translation_and_delays():
    # Deux blocs, coupures réseau arbitraires y compris au milieu d'une paire.
    t = np.arange(2*v.DC)/v.FS
    freq = v.SHIFT+300
    signal = .3*np.exp(2j*np.pi*freq*t)
    b = bytes(encode(signal,"ci16_le"))
    z, info = v.reduce_pol([b[:17], b[17:75555], b[75555:]], len(b))
    expected = np.exp(2j*np.pi*(freq-v.SHIFT)*(info["first"]/v.FS+np.arange(z.size)/v.RATE))
    assert np.max(abs(z-expected)) < .001
    assert info["first"] + (z.size-1)*v.DECIMATION + info["first"] < 2*v.DC
    with pytest.raises(ValueError):
        v.reduce_pol([b[:-1]],len(b))


def test_pol_phase_and_balance():
    x = np.arange(10,dtype=complex)
    y = -x*np.exp(-1j*np.deg2rad(v.PHASE))
    left,right = v.combine(x,y)
    np.testing.assert_allclose(left,x*np.sqrt(2))
    np.testing.assert_allclose(right,0,atol=1e-14)
    with pytest.raises(ValueError):
        v.combine(x,y[1:])


class Response(BytesIO):
    def __init__(self, data, status, content):
        super().__init__(data)
        self.status = status
        self.headers = {"Content-Range":content}


def test_range_resume(monkeypatch):
    parts = iter([(b"1234",206,"bytes 0-3/100"),(b"5678",206,"bytes 4-7/100")])
    calls = []
    def fetch(req, timeout):
        calls.append(req.get_header("Range"))
        return Response(*next(parts))
    monkeypatch.setattr(v,"urlopen",fetch)
    assert b"".join(v.stream("x",8)) == b"12345678"
    assert calls == ["bytes=0-7","bytes=4-7"]


@pytest.mark.parametrize("status,content",[(200,""),(206,"bytes 1-7/80"),(206,"bytes 0-8/80")])
def test_range_refusals(monkeypatch,status,content):
    monkeypatch.setattr(v,"urlopen",lambda *a,**k:Response(b"data",status,content))
    with pytest.raises(ValueError):
        list(v.stream("y",8))


def test_real_path_on_synthetic_polarizations(tmp_path,monkeypatch):
    # Le drapeau de provenance de la voie Zenodo est testé dans un répertoire pytest isolé.
    monkeypatch.setattr(v,"headers",lambda:{"x":"x","y":"y"})
    def signal(pol, size):
        rng=np.random.default_rng(42 if pol=="x" else 77)
        while size:
            n=min(v.DC*4,size)
            yield rng.bytes(n)
            size-=n
    monkeypatch.setattr(v,"stream",signal)
    path=v.prepare(tmp_path/"double",6,True)
    check=Reader(path)
    assert check.context["atelier"]["polarization"]=="LHCP"
    assert Reader(tmp_path/"double-RHCP").context["atelier"]["polarization"]=="RHCP"
    assert not check.context["atelier"]["data"]["x"]["full_digest_verified"]
    assert v.measure(path)["table"]["windows"]==2
