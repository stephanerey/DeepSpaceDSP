"""Fixture D13 reproductible. Échantillons colorés synthétiques sans entrée matérielle."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from deepspace.model import Frame
from deepspace.recovery import campaign
from deepspace.storage import Writer


def fixture(session, counts=(512, 512, 128), n=128, fs=64, *, complete=False):
    block = n*32
    guard = 128
    plan = dict(schema="D13/1", session_id="D13-simulation-1227", product="A",
                background="simulation", independent=True, seed=2026122707,
                witness="PCG64(2026122706), MA(1) complexe, blocs disjoints, garde 128 IQ",
                guard_samples=guard, fft_samples=n, levels_db_hz=[-15, -11, -7, -3, 1, 5])
    if complete:
        counts=(10000,10000,1000)
        plan.update(seed=2026122717,session_id="D13-simulation-1227-complet",
                    witness=plan["witness"].replace("2026122706","2026122716"))
    rng = np.random.Generator(np.random.PCG64(2026122716 if complete else 2026122706))
    with Writer(session, dict(session_id=plan["session_id"], provenance="simulation"),
                rotate_bytes=100_000_000 if complete else 5_000_000) as writer:
        first = 0
        for role, count in zip(("calibration", "validation", "injection"), counts):
            plan[role] = [["S1", str(first), count]]
            for _ in range(count):
                x = rng.standard_normal((block+guard+1, 2))
                white = x[:, 0] + 1j*x[:, 1]
                colored = (.015 * (white[:-1]+.3*white[1:])).astype("complex64")
                writer.write(Frame(colored, first, fs, center=8400e6, gain=12.,
                                   session=plan["session_id"], meta={"quality": {"simulated": True}}))
                first += len(colored)
    return plan


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--complet",action="store_true",help="10 000 + 10 000 + 1 000 témoins distincts")
    args = parser.parse_args()
    (Path(__file__).resolve().parents[1]/".local").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/".local") as temp:
        dest = Path(temp)/"synthetic"
        report = campaign(dest, fixture(dest,complete=args.complet), args.output)
        print("D13", report["threshold"], report["validation"], "qualifié", report["qualified"])
        for row in report["detection"]:
            print(row["cn0_db_hz"], "dB-Hz", row["triggered"]["exceedances"],
                  row["triggered_exact_pair"]["exceedances"], "/", row["n"])
