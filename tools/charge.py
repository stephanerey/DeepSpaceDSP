"""Essai de charge borné de 10 s. Depuis la racine, python -m tools.charge."""
from collections import Counter
from dataclasses import asdict, replace
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import platform
from shutil import disk_usage
from tempfile import TemporaryDirectory
from time import monotonic

import numpy as np
import psutil
import scipy

from deepspace.dsp import Channel, Config, FFT
from deepspace.pipeline import Pipeline
from deepspace.storage import Reader, estimate
from deepspace.timeline import simulation


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "proof"
FS, N, SECONDS, SEED = 2_000_000, 65536, 10, 20261226
RATES = {"A": (FS, 4), "B": (2_000, 8)}
MIB = 1 << 20


def simulate_cs16(digest):
    """Fixed attenuation halves I and Q, then quantize to signed little-endian pairs."""
    for frame in simulation(fs=FS, seconds=SECONDS, block=N, seed=SEED):
        q = np.rint(frame.iq.view("<f4") * 16384)
        if np.max(abs(q)) >= 32768:
            raise ValueError("Écrêtage de la source synthétique")
        raw = q.astype("<i2")
        digest.update(raw)
        x = raw.astype("<f4").view("<c8") / np.float32(32768)
        yield replace(frame, iq=x, meta={**frame.meta, "format": "CS16", "gain_linear": .5})


def queue_bytes(queue, disk):
    # A queue entry holds a reference to a read-only array, never count a command as IQ.
    with queue.mutex:
        entries = list(queue.queue)
    if disk:
        return sum(item[1][0].iq.nbytes for item in entries if item and item[0] == "data")
    return sum(item[1].iq.nbytes for item in entries if item)


def measure(path):
    process = psutil.Process()
    cfg = Config(factor=1000, a=FFT(N), b=FFT(4000))
    pipe = Pipeline(cfg)
    digest = sha256()
    context = {"provenance": "simulation", "formats": {"A": "ci16_le", "B": "cf32_le"}}
    pipe.record(path, "AB", context)
    samples = []
    render = Counter()
    start = monotonic()
    process.cpu_percent()
    pipe.start(simulate_cs16(digest), realtime=True, live=True)
    while True:
        finished = pipe.done.wait(.1)
        elapsed = monotonic() - start
        render.update(item[0] for item in pipe.drain())
        samples.append(dict(s=elapsed, accepted=pipe.timeline.stats["accepted"],
                            dsp_lag_ms=pipe.lag*1000, rss_bytes=process.memory_info().rss,
                            cpu_pct_one_core=process.cpu_percent(),
                            dsp_depth=pipe.work.qsize(), writer_depth=pipe.disk.qsize(),
                            queued_iq_bytes=queue_bytes(pipe.work, False)+queue_bytes(pipe.disk, True)))
        if finished or elapsed > 15:
            break
    pipe.close(timeout=5)
    elapsed = monotonic() - start
    cpu_s = sum((point["s"] - prev) * point["cpu_pct_one_core"] / 100
                for point, prev in zip(samples, [0.] + [s["s"] for s in samples]))
    reader = Reader(path, recover=True)
    # Force hash/length validation and read back 3 disjoint areas in the two products.
    counts = {k: sum(p["count"] for p in reader.parts if p["product"] == k) for k in RATES}
    radius = Channel(cfg.factor).radius
    expected = {"A": FS*SECONDS, "B": (FS*SECONDS-2*radius+cfg.factor-1)//cfg.factor}
    payload = sum((path/part["file"]).stat().st_size for part in reader.parts)
    short_hashes = {}
    for product in RATES:
        stride = 1 if product == "A" else cfg.factor
        left = 0 if product == "A" else radius
        for label, offset in [("start", 0), ("middle", counts[product]//2), ("end", counts[product]-256)]:
            if min(offset, counts[product]-offset-256) < 0:
                continue
            begin = left + stride*offset
            try:
                excerpt = reader.extract(begin, begin + 256*stride, product)
                short_hashes[f"{product}_{label}"] = sha256(excerpt).hexdigest()
            except ValueError:
                short_hashes[f"{product}_{label}"] = None
    archived = {p["product"]: p["sha256"] for p in reader.parts}
    stats = {k: v for k, v in pipe.counts.items() if k != "bytes"}
    lag = [s["dsp_lag_ms"] for s in samples]
    queue_bound = (pipe.work.maxsize+pipe.disk.maxsize)*N*16 + pipe.timeline.budget
    rss_peak = max(s["rss_bytes"] for s in samples)
    checks = dict(data_counts=counts == expected,
                  source_digest=archived.get("A") == digest.hexdigest(),
                  extracts=len(short_hashes) == 6 and all(short_hashes.values()),
                  no_loss=not any(v for k, v in stats.items() if k.endswith("_lost"))
                          and pipe.timeline.stats["accepted"] == FS*SECONDS,
                  rss_under_2GiB=rss_peak <= 2*1024*MIB,
                  queues_under_256MiB=queue_bound <= 256*MIB,
                  clean_close=not pipe.error and not reader.incomplete and pipe.writer_state == "Clos")
    return dict(config=asdict(cfg), elapsed_s=elapsed, duration_iq_s=SECONDS, seed=SEED,
                expected_pairs=expected, pairs=counts, input_pairs_per_s=counts["A"]/elapsed,
                payload_bytes=payload, payload_bytes_per_s=payload/elapsed,
                nominal_payload_bytes_per_s=sum(fs*width for fs, width in RATES.values()),
                planned_rate_pairs_per_s=FS, source_sha256=digest.hexdigest(),
                archived_sha256=archived, reloaded_256_cf32_sha256=short_hashes,
                cpu_pct_one_core=100*cpu_s/elapsed, cpu_pct_host_capacity=100*cpu_s/elapsed/psutil.cpu_count(),
                rss_peak_bytes=rss_peak, max_queue_iq_bytes=max(s["queued_iq_bytes"] for s in samples),
                queue_bound_iq_bytes=queue_bound, lag_p95_ms=float(np.percentile(lag, 95)),
                lag_max_ms=max(lag), timeline=dict(pipe.timeline.stats), counters=stats,
                dsp_useful_s=pipe.useful, fft_render_drained=dict(render), error=pipe.error,
                reason=pipe.reason, checks=checks, samples=samples)


def main():
    OUT.mkdir(exist_ok=True)
    free = disk_usage(OUT).free
    if not estimate(SECONDS, RATES, free)["enough"]:
        raise OSError("Place disque insuffisante")
    with TemporaryDirectory(prefix="charge-", dir=OUT) as directory:
        record = measure(Path(directory))
    record.update(command="python -m tools.charge", volume=ROOT.drive, free_bytes_before=free,
                  free_bytes_after=disk_usage(OUT).free, budget_8h=estimate(8*3600, RATES, free),
                  environment=dict(os=platform.platform(), cpu=platform.processor(),
                                   logical_cpus=psutil.cpu_count(), python=platform.python_version(),
                                   numpy=np.__version__, scipy=scipy.__version__),
                  finished_utc=datetime.now(timezone.utc).isoformat(),
                  limitations=[
                      "10 s, sans garantie de stabilité, de durée soutenue ou de performance en station.",
                      "Simulation, quantification CS16 et empreinte source comprises dans le coût CPU.",
                      "Deux voies de FFT drainées à environ 10 Hz sans widgets ni mesure de réponse GUI.",
                      "Mesures de files, RSS et retard par sondage 100 ms. Le débit inclut la fermeture.",
                      "Les durées utiles excluent les transitoires FIR et les fenêtres incomplètes.",
                      "Volume 8 h estimé avec 10 % de marge, hors métadonnées. Aucune endurance réalisée."])
    (OUT/"charge.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in record.items() if k != "samples"}, indent=2))
    if not all(record["checks"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
