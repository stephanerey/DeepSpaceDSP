"""D13. Campagne locale sur une session close. Toute injection est une simulation."""

from dataclasses import replace
from hashlib import file_digest, sha256
import json
from math import log10, sqrt
from pathlib import Path
import platform

import numpy as np

from .model import index
from .qualification import FS, N, FREQUENCIES, SLOPES, PREFIX, inject, proportion, scores
from .storage import Reader


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _write(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        file.write("\n")


def _hash(iq):
    return sha256(iq.astype("<c8", copy=False)).hexdigest()


ROLES = ("calibration", "validation", "injection")


def _check(plan, reader):
    fields = {"schema", "session_id", "product", "background", "witness", "independent",
              "seed", "fft_samples", "levels_db_hz", "guard_samples", *ROLES}
    if not isinstance(plan, dict) or set(plan) != fields or plan["schema"] != "D13/1":
        raise ValueError("Champs du plan D13/1 incomplets ou inconnus")
    if plan["session_id"] != reader.session or plan["product"] not in ("A", "B", "F"):
        raise ValueError("Session ou produit du plan incompatible")
    if plan["independent"] is not True or not isinstance(plan["witness"], str) or not plan["witness"].strip():
        raise ValueError("Déclarer la provenance et l’indépendance des témoins")
    background = plan["background"]
    kind = str(reader.manifest.get("provenance", "")).lower()
    if (background not in ("simulation", "off", "cold_sky") or
            (background == "simulation" and kind != "simulation") or
            (background != "simulation" and kind not in
             ("real", "observation", "measured", "sdrbridge", "soapysdr"))):
        raise ValueError("Provenance du fond non documentée ou contradictoire")
    if background == "cold_sky" and not (reader.manifest.get("station") and reader.manifest.get("target")):
        raise ValueError("Le ciel froid déclaré exige la station et la cible d’origine")
    if type(plan["fft_samples"]) is not int or not 64 <= plan["fft_samples"] <= 32768:
        raise ValueError("FFT requise entre 64 et 32 768 IQ")
    if type(plan["guard_samples"]) is not int or plan["guard_samples"] < 0:
        raise ValueError("Garde en échantillons source invalide")
    if type(plan["seed"]) is not int or not 0 <= plan["seed"] < 2**64:
        raise ValueError("Graine PCG64 invalide")
    levels = plan["levels_db_hz"]
    if (not isinstance(levels, list) or not 2 <= len(levels) <= 16 or
            any(type(x) not in (int, float) or not -300 <= x <= 100 for x in levels)
            or levels != sorted(set(levels))):
        raise ValueError("Deux à seize niveaux de C/N₀ distincts et croissants requis")
    for role in ROLES:
        groups = plan[role]
        if not isinstance(groups, list) or not groups:
            raise ValueError("Groupe de témoins manquant")
        for group in groups:
            if (not isinstance(group, list) or len(group) != 3 or not isinstance(group[0], str)
                    or not group[0] or type(group[2]) is not int or group[2] <= 0):
                raise ValueError("Chaque groupe doit indiquer segment, indice initial et effectif")
            index(group[1])


class _Inputs:
    """L'intervalle de chaque essai est en indices A, y compris les ailes de FIR."""
    def __init__(self, plan, reader):
        self.reader, self.plan = reader, plan
        self.product = plan["product"]
        self.ranges = {role: [] for role in ROLES}
        self.parts, self.hashes, self.seen = {}, {}, set()
        self.domain = None
        intervals = []
        guard = plan["guard_samples"]
        for role in ROLES:
            for segment, ref, count in plan[role]:
                first = index(ref)
                head = next(reader.frames(self.product, first, first+1, 1, segment=segment), None)
                if head is None or head.first != first:
                    raise ValueError("Début de témoin absent ou décalé de la grille")
                self._verify(head)
                stride, radius = self.domain["stride"], self.domain["radius"]
                if guard < 2*radius or guard % stride:
                    raise ValueError("Garde insuffisante pour les ailes FIR ou hors grille")
                span = plan["fft_samples"] * PREFIX[-1] * stride
                end = first + count * span + (count - 1) * guard
                ok, info = reader.availability(first, end, self.product, segment=segment)
                if not ok:
                    raise ValueError(info)
                intervals.append((first, end))
                for start in range(first, end, span+guard):
                    self.ranges[role].append((segment, start, start+span))
        ordered = sorted(intervals)
        if any(start < prev+guard for (_, prev), (start, _) in zip(ordered, ordered[1:])):
            raise ValueError("Témoins superposés ou garde insuffisante entre groupes")

    def _verify(self, frame):
        meta = frame.meta
        actual = meta.get("quality") or {}
        if (self.plan["background"] != "simulation" and
                (actual.get("simulated") or frame.source.lower() == "simulation" or meta.get("injection"))):
            raise ValueError("Une simulation ne certifie pas un témoin réel")
        if meta.get("agc") or actual.get("clipped") or actual.get("dropped"):
            raise ValueError("Gain automatique, écrêtage ou perte sur les témoins")
        radius = meta.get("radius", 0 if self.product == "A" else None)
        if type(radius) is not int or radius < 0:
            raise ValueError("Support du filtre inconnu")
        signature = dict(fs_hz=frame.fs, center_hz=frame.center, source=frame.source,
                         gain_db=frame.gain, radius=radius,
                         **{key:meta.get(key) for key in ("channel", "stride", "format", "law",
                            "input_center_hz", "bandwidth_hz", "rf_revision", "conversion_revision",
                            "server_run_id", "gains", "polarization", "adapter_version")})
        if self.domain is not None and self.domain != signature:
            raise ValueError("Domaine des témoins incompatible avec la calibration")
        self.domain = signature

    def trials(self, role, repeat=False):
        for i, (segment, first, stop) in enumerate(self.ranges[role]):
            chunks, parts = [], []
            initial = None
            expected = first
            for f in self.reader.frames(self.product, first, stop, segment=segment):
                self._verify(f)
                if (f.first != expected or initial is not None and
                        (initial.identity != f.identity or f.meta.get("discontinuity"))):
                    raise ValueError("Témoin discontinu")
                if initial is None:
                    initial = f
                chunks.append(f.iq)
                part = f.meta["part_id"]
                parts.append(part)
                self.parts[part] = True
                expected += f.count*f.meta["stride"]
            if initial is None or expected != stop:
                raise ValueError("Témoin incomplet")
            data = np.concatenate(chunks)
            if not np.isfinite(data).all() or not np.any(data):
                raise ValueError("Témoin silencieux ou non fini")
            fingerprint = _hash(data)
            if repeat:
                if self.hashes[role, i] != fingerprint:
                    raise ValueError("Données modifiées après le premier passage")
            else:
                if fingerprint in self.seen:
                    raise ValueError("IQ dupliqués entre témoins")
                self.seen.add(fingerprint)
                self.hashes[role, i] = fingerprint
            record = dict(role=role, trial=i, segment=segment, start=str(first), stop=str(stop),
                          source_sha256=fingerprint, parts=list(dict.fromkeys(parts)))
            # L'injection et la recherche démarrent au même instant du témoin.
            yield replace(initial, iq=data, origin=first), record


class _Grid:
    """Même recherche aux deux durées, étalonnée sur les témoins de chaque plan."""
    def __init__(self, fs, n):
        self.n, self.fs = n, fs
        ratio = (fs/n) / (FS/N)
        self.freq = FREQUENCIES * ratio
        self.slopes = SLOPES * ratio**2
        self.durations = [m*n/fs for m in PREFIX]
        self.side = np.r_[np.arange(-30, -23), np.arange(24, 31)]
        self.bins = np.arange(-16, 17)
        if n != N:
            t = np.arange(n*PREFIX[-1]) / fs
            self.phase = np.exp(-1j*np.pi*self.slopes[:, None]*t**2)

    def noise(self, iq):
        transforms = np.fft.fft(iq.astype(complex).reshape(-1, self.n), axis=-1)
        return float(np.mean(abs(transforms[:, self.side])**2)/(self.fs*self.n))

    def search(self, iq, n0):
        data = iq.astype(np.complex128) / sqrt(self.fs*n0)
        if self.n == N:
            # La phase en cycles par échantillon est invariante au rapport des débits.
            z = scores(data[None])[0]
        else:
            z = np.empty((len(PREFIX), len(self.slopes), len(self.freq)))
            for d, phase in enumerate(self.phase):
                windows = (data*phase).reshape(-1, self.n)
                power = abs(np.fft.fft(windows, axis=-1)[:, self.bins])**2/self.n
                for p, count in enumerate(PREFIX):
                    z[p, d] = (power[:count].mean(axis=0)-1)*sqrt(count)
        if not np.isfinite(z).all():
            raise ValueError("Scores hors domaine")
        by_duration = z.reshape(len(PREFIX), -1)
        peaks = by_duration.max(axis=1)
        pairs = by_duration.argmax(axis=1)
        chosen = int(peaks.argmax())
        return dict(z_max=float(peaks[chosen]), chosen_pair=int(pairs[chosen]),
                    chosen_duration_s=self.durations[chosen], peaks=peaks.tolist(), pairs=pairs.tolist())

    def describe(self):
        return dict(freq_hz=self.freq.tolist(), slopes_hz_s=self.slopes.tolist(),
                    durations_s=self.durations, fft_samples=self.n, fs_hz=self.fs,
                    window="rectangular", overlap=0, mask=None, enbw_hz=self.fs/self.n,
                    noise_side_bins=self.side.tolist(), order="prefix, slope, frequency",
                    hypotheses=len(self.freq)*len(self.slopes)*len(PREFIX))


def _simulate(inputs, grid, n0, threshold, log):
    levels = inputs.plan["levels_db_hz"]
    n = len(inputs.ranges["injection"])
    rng = np.random.Generator(np.random.PCG64(inputs.plan["seed"]))
    counts = np.zeros((len(levels), 1+len(PREFIX), 2), dtype=int)
    for frame, record in inputs.trials("injection"):
        code = int(rng.integers(len(grid.slopes)*len(grid.freq)))
        d, b = divmod(code, len(grid.freq))
        truth = dict(frequency_hz=float(grid.freq[b]), slope_hz_s=float(grid.slopes[d]),
                     phase_rad=float(rng.uniform(0, 2*np.pi)), noise_psd=n0)
        for k, level in enumerate(levels):
            injected = inject(frame, **truth, cn0_db_hz=level)
            r = grid.search(injected.iq, n0)
            hits = np.asarray([r["z_max"], *r["peaks"]]) > threshold
            exact = np.asarray([r["chosen_pair"], *r["pairs"]]) == code
            counts[k, :, 0] += hits
            counts[k, :, 1] += hits & exact
            log.write(_json(dict(**record, **r, **truth, provenance="simulation",
                           injected_sha256=_hash(injected.iq), cn0_db_hz=level, injected_pair=code,
                           triggered=bool(hits[0]), recovered=bool(hits[0] and exact[0]))) + "\n")

    def summarize(totals):
        return dict(triggered=proportion(int(totals[0]), n),
                    triggered_exact_pair=proportion(int(totals[1]), n))

    return [dict(n=n, cn0_db_hz=level, snr_bin_db=level-10*log10(grid.fs/grid.n),
                 **summarize(count[0]), by_duration=[
                     dict(seconds=duration, **summarize(row))
                     for duration, row in zip(grid.durations, count[1:])])
            for count, level in zip(counts, levels)]


def campaign(session, plan, output):
    """Publier les résultats dans un dossier neuf hors capture. Retourner report.json."""
    reader = Reader(session)
    output = Path(output).resolve()
    if output.is_relative_to(reader.path) or output.exists():
        raise ValueError("Choisir un nouveau répertoire extérieur à la session")
    _check(plan, reader)
    plan = json.loads(_json(plan))
    inputs = _Inputs(plan, reader)
    grid = _Grid(inputs.domain["fs_hz"], plan["fft_samples"])
    noise = [grid.noise(f.iq) for f, _ in inputs.trials("calibration")]
    n0 = float(np.mean(noise))
    if not np.isfinite(n0) or n0 <= 0:
        raise ValueError("Densité de bruit latérale inutilisable")
    output.mkdir(parents=True)
    with (output/"trials.jsonl").open("x", encoding="utf-8") as log:
        maxima = []
        for f, record in inputs.trials("calibration", repeat=True):
            r = grid.search(f.iq, n0)
            maxima.append(r["z_max"])
            log.write(_json(dict(**record, **r, side_psd=noise[record["trial"]]))+"\n")
        threshold = float(np.quantile(maxima, .995, method="higher"))
        profile = dict(plan=plan, domain=inputs.domain, grid=grid.describe(), n0_fs_per_hz=n0,
                       calibration_n=len(maxima), threshold=threshold, decision="strictly greater",
                       calibration_quantile=.995, method="higher", validation_limit=.01,
                       numpy=np.__version__, python=platform.python_version(), random="PCG64",
                       input_provenance=reader.manifest["provenance"],
                       session_sha256=sha256((reader.path/"session.json").read_bytes()).hexdigest(),
                       parts_sha256=sha256((reader.path/reader.manifest["parts"]).read_bytes()).hexdigest())
        # Le seuil et le domaine sont écrits avant tout calcul sur la validation.
        log.flush()
        _write(output/"frozen.json", profile)
        n = len(inputs.ranges["validation"])
        false_alarms = 0
        for f, record in inputs.trials("validation"):
            r = grid.search(f.iq, n0)
            hit = r["z_max"] > threshold
            false_alarms += hit
            log.write(_json(dict(**record, **r, side_psd=grid.noise(f.iq), triggered=hit))+"\n")
        validation = dict(n=n, **proportion(false_alarms, n))
        detection = _simulate(inputs, grid, n0, threshold, log)
    enough = len(maxima) >= 10000 and n >= 10000 and detection[0]["n"] >= 1000
    qualified = enough and validation["wilson_95"][1] <= .01
    with (output/"trials.jsonl").open("rb") as stream:
        log_sha256 = file_digest(stream, "sha256").hexdigest()
    report = dict(**profile, provenance="simulation", validation=validation,
                  detection=detection, qualified=qualified, sufficient_counts=enough,
                  trials_sha256=log_sha256,
                  intervals="Wilson 95%, paired across levels and durations",
                  qualification_scope="Declared background and frozen search only",
                  frozen_sha256=sha256((output/"frozen.json").read_bytes()).hexdigest(),
                  source_parts={p["part_id"]: p["sha256"] for p in reader.parts
                                if p["part_id"] in inputs.parts})
    (output/"recovery.svg").write_text(chart(report), encoding="utf-8")
    _write(output/"report.json", report)
    return report



def chart(report):
    """Probabilités marginales au seuil global. Une barre par IC bilatéral."""
    rows = report["detection"]
    width = max(1050, 130*len(rows))
    subtitle = ("Critère local de fausses alarmes satisfait" if report["qualified"]
                else "Profil non qualifié • résultat descriptif")
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="505" '
           f'viewBox="0 0 {width} 505">',
           '<title>D13 • Récupération sur des copies de témoins</title>',
           '<rect width="100%" height="100%" fill="#071522"/>',
           '<g font-family="Segoe UI, sans-serif" fill="#dceaf4">']

    def label(x, y, value, size=14, anchor="start", color="#dceaf4"):
        svg.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
                   f'fill="{color}">{value}</text>')

    label(32, 38, "D13    /    SIMULATION    •    Injection et récupération", 23)
    label(32, 65, f"{subtitle}   ·   {rows[0]['n']} essais par niveau   ·   Wilson à 95 %"
          f"   ·   seuil global {report['threshold']:.4f}", color="#ffcc78")
    durations = report["grid"]["durations_s"]
    tags = ["Deux durées", *(f"{value:.5g} s" for value in durations)]
    colors = ["#ddcbff", "#42d5dc", "#ffc378"]
    for j, (tag, color) in enumerate(zip(tags, colors)):
        label(34+j*150, 100, "●  " + tag, 15, color=color)
    v = report["validation"]
    label(width-36, 100, f"Fausses alarmes   {v['exceedances']} / {v['n']}", anchor="end")
    xs = np.asarray([r["cn0_db_hz"] for r in rows])
    # Les niveaux sont des catégories d'essais, même si les pas varient.
    for i, (metric, title) in enumerate([("triggered", "Seuil dépassé"),
                                         ("triggered_exact_pair", "Seuil dépassé et couple exact")]):
        left, right = 70+i*width/2, width/2-36+i*width/2
        label(left, 145, title, 17)
        for percent in range(0, 101, 20):
            y = 418 - 2.45 * percent
            svg.append(f'<path d="M{left},{y} H{right}" stroke="#29465d"/>')
            label(left-8, y+5, f"{percent} %", 12, "end", "#abc2d7")
        locations = np.linspace(left+18, right-18, len(xs))
        for x, level in zip(locations, xs):
            label(x, 443, f"{level:.5g}", 12, "middle")
        for j, color in enumerate(colors):
            points = []
            for x, row in zip(locations, rows):
                x += (j-1)*6
                value = (row if j == 0 else row["by_duration"][j-1])[metric]
                y = 418 - 245*value["fraction"]
                bottom, top = (418-245*p for p in value["wilson_95"])
                svg.append(f'<path d="M{x-3},{bottom} h6 m-3,0 V{top} m-3,0 h6" '
                           f'stroke="{color}" stroke-width="1.5" fill="none"/>')
                svg.append(f'<circle cx="{x}" cy="{y}" r="3" fill="{color}"/>')
                points.append(f"{x},{y}")
            svg.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="{color}" '
                       'stroke-width="1.6"/>')
        label((left+right)/2, 478, "C/N₀ injecté par niveau (dB-Hz)", 14, "middle", "#abc2d7")
    return "\n".join(svg + ["</g></svg>"])


def main():
    import argparse
    from .telemetry import json_message

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        plan = json_message(args.plan.read_text(encoding="utf-8-sig"))
        report = campaign(args.session, plan, args.output)
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    result = report["validation"]
    state = "critère local satisfait" if report["qualified"] else "non qualifié"
    print(f"D13 · simulation · {state} · {result['exceedances']}/{result['n']} faux positifs")
    print(args.output/"report.json")


if __name__ == "__main__":
    main()
