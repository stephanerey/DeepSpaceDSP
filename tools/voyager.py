"""Atelier de réglage Voyager 1, scan ATA 4g du 14/11/2020. Hors ligne par défaut."""
import argparse
from dataclasses import asdict, replace
from datetime import datetime
import hashlib
from http.client import IncompleteRead
import json
from pathlib import Path
import re
import time
from urllib.request import Request, urlopen

import numpy as np

from deepspace.dsp import Config, Engine, FFT, Stage
from deepspace.formats import decode
from deepspace.model import Frame, Law
from deepspace.storage import Reader, Writer, publish

ROOT = Path(__file__).resolve().parents[1]
TABLE = Path(__file__).with_name("ata_20201114.csv")
ZENODO = "https://zenodo.org/records/4521217/files/Voyager-1_2020-11-14T18:48:23.992418_1"
HEADER_DIGESTS = {
    "x": "6cd5e3bf5e975fc194bc2c73a268dea53cee89f5ae265f0cb57bd1f2f46431e1",
    "y": "0114c5e4cf3998f4df49b0f5905408c0a722e189251a9ab3ba5adda29d16d392",
}
START = "2020-11-14T18:48:36.372171"
FC, FS, SHIFT = 8419700000, 960000, -5200
DECIMATION, DC = 256, 2**19
RATE, CENTER = FS // DECIMATION, FC + SHIFT
RECOVERED = 8420430170.730469  # repère publié, connu avant l'exercice
PHASE = -131.25


def law_for(first=0):
    """Temps relatif au premier IQ conservé. Pas d'extrapolation ni de garantie UTC."""
    pairs = []
    for line in TABLE.read_text(encoding="ascii").splitlines()[1:]:
        stamp, rate = line.split(",")
        delta = datetime.fromisoformat("2020-11-14T"+stamp) - datetime.fromisoformat(START)
        pairs.append((delta.total_seconds()-first/FS, RECOVERED-CENTER-FC*float(rate)/299792.458))
    return Law(table=tuple(pairs), source="JPL Horizons · Hat Creek · fréquence publiée",
               target="Voyager 1")


def config(first=0):
    return Config(law_for(first), 2, FFT(1024), FFT(4096, "boxcar"))


def headers():
    result = {}
    for pol, digest in HEADER_DIGESTS.items():
        with urlopen(ZENODO+pol+".sigmf-meta", timeout=60) as response:
            data = response.read(2048)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"En-tête Zenodo {pol.upper()} différent du scan 4g vérifié")
        meta = json.loads(data)
        if meta["captures"] != [{"core:datetime": START, "core:frequency": FC, "core:sample_start": 0}]:
            raise ValueError("Origine temporelle ou fréquentielle différente")
        result[pol] = meta["global"]["core:sha512"]
    return result


def stream(pol, size):
    """Seules les plages demandées sont admises. Reprendre au dernier octet livré."""
    pos = failures = 0
    total = None
    while pos < size:
        req = Request(ZENODO+pol+".sigmf-data",
                      headers={"Range": f"bytes={pos}-{size-1}", "Accept-Encoding": "identity"})
        try:
            with urlopen(req, timeout=90) as response:
                m = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
                if response.status != 206 or not m:
                    raise ValueError("Le serveur ne fournit pas la plage d'IQ demandée")
                start, end, length = map(int, m.groups())
                if (start != pos or not start <= end < size or length < size or length % 4
                        or total not in (None, length)):
                    raise ValueError("Plage d'IQ incompatible ou incomplète")
                total = length
                while pos <= end:
                    data = response.read(min(DC*4, end+1-pos))
                    if not data:
                        raise OSError("Interruption du transfert")
                    pos += len(data)
                    yield data
        except (OSError, IncompleteRead) as exc:
            failures += 1
            if failures > 3 or getattr(exc, "code", 0) in (401, 403, 404, 416, 429):
                raise
            time.sleep(2**failures)


class Extract:
    """FIR en continu, 960 kHz → 30 kHz, transposition fixe, puis 3 750 Hz."""
    def __init__(self):
        self.one, self.two, self.three = Stage(8, False), Stage(4, True), Stage(8, True)
        self.delay = self.one.delay + 8*self.two.delay
        self.first = self.delay + 32*self.three.delay
        self.count = 0
        self.power = 0.

    def push(self, x):
        x = x - x.mean(dtype=np.complex128)
        self.power += np.vdot(x, x).real
        z = self.two.push(self.one.push(x))
        n = self.delay + 32*(self.count+np.arange(z.size, dtype=np.int64))
        self.count += z.size
        mixed = z*np.exp(-2j*np.pi*((n*SHIFT) % FS)/FS)
        return self.three.push(mixed)


def reduce_pol(chunks, size):
    """Retrait du continu sur blocs de 2^19 IQ alignés sur le début du scan."""
    fir, digest = Extract(), hashlib.sha512()
    buf, values = bytearray(), []
    received = 0
    for data in chunks:
        received += len(data)
        if received > size:
            raise ValueError("Trop de données")
        digest.update(data)
        buf.extend(data)
        while len(buf) >= DC*4:
            values.append(fir.push(decode(buf[:DC*4], "ci16_le")))
            del buf[:DC*4]
    if received != size or not values or fir.power <= 0:
        raise ValueError("Extrait tronqué, vide ou nul")
    used = size // (DC*4)*DC
    rms = float(np.sqrt(fir.power/used))
    return np.concatenate(values)/rms, dict(bytes=received, used=used, first=fir.first,
        rms=rms, sha512_prefix=digest.hexdigest())


def combine(x, y):
    if x.shape != y.shape:
        raise ValueError("Polarisations désalignées")
    z = np.exp(1j*np.deg2rad(PHASE))*y
    return (x-z)/np.sqrt(2), (x+z)/np.sqrt(2)


def simulated(seconds):
    """Signal volontairement plus facile que celui de l'ATA, sans aucune mesure réelle."""
    rng = np.random.default_rng(20201114)
    n = RATE*seconds
    t = np.arange(n)/RATE
    phase = law_for().evaluate(t)[1]
    noise = (rng.standard_normal(n)+1j*rng.standard_normal(n))/np.sqrt(2)
    return (.04*(noise + np.sqrt(2/4096)*np.exp(2j*np.pi*phase))).astype("<c8")


def save(path, iq, metadata):
    simulated_data = metadata["simulated"]
    context = dict(provenance="simulation pédagogique" if simulated_data else "ATA 4g · extrait dérivé",
                   target={"name": "Voyager 1 · exercice"}, processing=asdict(config(metadata["first"])),
                   products=["A"], atelier=metadata, rf={"center": CENTER, "sigma": 1})
    source = "simulation" if simulated_data else "Zenodo 4521217 · 4g"
    frame = Frame(iq.astype("<c8"), 0, RATE, CENTER, source=source,
                  meta={"quality": {"simulated": simulated_data}, "format": "CF32",
                        "polarization": metadata.get("polarization"), "bandwidth_hz": .8*RATE,
                        "time": {"time_domain": "relative_file", "utc": None, "uncertainty_s": None}})
    with Writer(path, context) as writer:
        writer.write(frame)
    return path


def prepare(path, seconds, real=False):
    if not 5 <= seconds <= 1871:
        raise ValueError("Durée attendue de 5 à 1871 secondes")
    if path.exists():
        raise FileExistsError(f"Session déjà présente, choisir un autre dossier · {path}")
    metadata = dict(first=0, simulated=not real, duration_requested_s=seconds,
                    source_center_hz=FC, training_frequency_hz=RECOVERED, shift_hz=SHIFT,
                    horizons_csv_sha256=hashlib.sha256(TABLE.read_bytes()).hexdigest(),
                    time_assumption="Horodatage SigMF interprété en UTC pour la loi seule")
    if not real:
        return save(path, simulated(seconds), metadata)
    expected = headers()
    size = int(seconds*FS)*4
    raw, details = {}, {}
    for pol in ("x", "y"):
        print(f"ATA 4g {pol.upper()} · lecture et filtrage de {size/1e6:g} Mo", flush=True)
        raw[pol], details[pol] = reduce_pol(stream(pol, size), size)
        details[pol].update(metadata_sha256=HEADER_DIGESTS[pol],
                            sha512_original=expected[pol], full_digest_verified=False)
    if details["x"]["first"] != details["y"]["first"]:
        raise ValueError("Décalage des filtres X/Y")
    left, right = combine(raw["x"], raw["y"])
    metadata.update(first=details["x"]["first"], start=START, stride=DECIMATION, data=details,
                    scan=1, antenna="4g", source_rate_hz=FS, dc_block_iq=DC, channels=["1x","1y"],
                    credit="Daniel Estévez · CC BY 4.0 · https://doi.org/10.5281/zenodo.4521217",
                    transformation="DC, FIR, translation fixe, décimation, RMS et synthèse circulaire",
                    phase_deg=PHASE, polarization="LHCP")
    save(path, left, metadata)
    save(path.with_name(path.name+"-RHCP"), right, dict(metadata, polarization="RHCP"))
    return path


def measure(path):
    reader = Reader(path)
    cfg = Config.load(reader.context["processing"])
    q0 = float(cfg.law.evaluate(0)[0])
    result = {"session": reader.path.name, "simulated": reader.context["atelier"]["simulated"],
              "q0_hz": q0, "reference_hz": RECOVERED, "bin_hz": RATE/cfg.factor/cfg.b.n}
    for mode, law in (("table", cfg.law), ("fixed", Law(q0))):
        engine = Engine(replace(cfg, law=law))
        for frame in reader.frames():
            engine.process(frame)
            if engine.reason:
                raise ValueError(engine.reason)
        if not engine.count:
            raise ValueError("Pas de fenêtre complète")
        hz = cfg.b.grid(RATE/cfg.factor)[0]
        psd = engine.total/engine.count
        noise = psd[(abs(hz) >= 100) & (abs(hz) <= 500)].mean()
        ratio = psd/noise
        roi = np.flatnonzero(abs(hz) <= 25)
        peak = int(roi[np.argmax(ratio[roi])])
        result[mode] = dict(windows=engine.count, useful_s=engine.count*cfg.b.n*cfg.factor/RATE,
                            peak_in_25hz=float(hz[peak]), peak_ratio=float(ratio[peak]),
                            center_ratio=float(ratio[len(ratio)//2]))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zenodo", type=int, metavar="SECONDES",
                        help="Télécharger 7,68 Mo/s pour les deux voies du scan 1")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--measure", type=Path, help="Recalculer une session d'exercice existante")
    args = parser.parse_args()
    if args.measure:
        paths = [args.measure]
    else:
        real = args.zenodo is not None
        name = f"Voyager-4g-{args.zenodo}s" if real else "Voyager-exercice"
        path = args.output or ROOT/"sessions"/name
        other = path.with_name(path.name+"-RHCP")
        if real and other.exists():
            parser.error(f"Dossier témoin déjà présent · {other}")
        paths = [prepare(path, args.zenodo if real else 300, real)]
        if real:
            paths.append(other)
    for path in paths:
        result = measure(path)
        print(json.dumps(result, indent=2))
        if not args.measure:
            publish(path/"atelier.json", result)


if __name__ == "__main__":
    main()
