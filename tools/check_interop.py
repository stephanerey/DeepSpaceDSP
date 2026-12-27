"""Cross-check I02 independently. Run with python -m tools.check_interop [--wav PATH]."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import tempfile

import numpy as np

from deepspace import formats
from deepspace.model import Frame

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / ".local/i02ref"))

from cffi import FFI
import sigmf
from sigmf import sigmffile, validate
import soundfile as sf

# libsndfile public chunk API (include/sndfile.h), not wrapped in soundfile 0.13.
# Use the same native library as SoundFile so that file handles never cross DLLs.
ffi = FFI()
ffi.cdef("""
    typedef struct {
        char id[64];
        unsigned id_size;
        unsigned datalen;
        void *data;
    } SF_CHUNK_INFO;
    int sf_set_chunk(void *, const SF_CHUNK_INFO *);
    void *sf_get_chunk_iterator(void *, const SF_CHUNK_INFO *);
    int sf_get_chunk_data(void *, SF_CHUNK_INFO *);
""")
lib = ffi.dlopen(sf._full_path)
FS, CENTER = 2000, 1_420_000_000
T0 = "2026-01-02T03:04:05.000Z"
X = np.tile(np.array([.5, .5j, -.5, -.5j], np.complex64), 500)
CHANNELS = np.column_stack((X.real, X.imag))
# Two SYSTEMTIMEs, center frequency, unused fields. Layout per SDRangel WAVFileRecord.
AUX = struct.pack("<16HI128x", 2026, 1, 5, 2, 3, 4, 5, 0,
                  2026, 1, 5, 2, 3, 4, 6, 0, CENTER)


def require(ok, label):
    if not ok:
        raise AssertionError(label)


def handle(stream):
    return ffi.cast("void *", int(sf._ffi.cast("uintptr_t", stream._file)))


def aux_chunk(content):
    chunk = ffi.new("SF_CHUNK_INFO *")
    chunk.id = b"auxi"
    chunk.id_size = 4
    buf = ffi.new("char[]", content)
    chunk.data = buf
    chunk.datalen = len(content)
    return chunk, buf  # Native storage must live until sf_close.


def cross_wav(folder, variant, fmt, subtype):
    key = f"{variant}_{fmt}"
    source = folder / (f"baseband_{CENTER}Hz_{key}.wav" if variant == "SDR++"
                       else f"{key}.wav")
    with sf.SoundFile(source, "w", samplerate=FS, channels=2, subtype=subtype) as ref:
        if variant == "HDSDR":
            chunk, keep = aux_chunk(AUX)
            require(lib.sf_set_chunk(handle(ref), chunk) == 0, "sf_set_chunk")
        ref.write(CHANNELS)
    blocks = list(formats.iter_wav(source, block=113))
    require(all(b.fs == FS and b.center == CENTER and b.source == variant for b in blocks),
            "RIFF parameters")
    require(np.array_equal(np.concatenate([b.iq for b in blocks]), X), "RIFF IQ input")
    if variant == "HDSDR":
        header = blocks[0].meta["wav"]
        require(header["auxi_hex"] == AUX.hex() and header["start"] == T0[:-5]
                and header["stop"] == "2026-01-02T03:04:06", "auxi input")
    frame = Frame(X, 0, FS, CENTER, meta={"time": {"time_domain": "utc_qualified", "utc": T0}})
    out, = formats.write_wav(folder / f"export_{key}.wav", frame, variant, fmt)
    with sf.SoundFile(out) as ref:
        require(ref.channels == 2 and ref.samplerate == FS and ref.subtype == subtype,
                "RIFF format")
        if variant == "HDSDR":
            chunk, buf = aux_chunk(bytes(164))
            it = lib.sf_get_chunk_iterator(handle(ref), chunk)
            require(it != ffi.NULL and lib.sf_get_chunk_data(it, chunk) == 0, "sf_get_chunk_data")
            require(chunk.datalen == 164 and ffi.buffer(buf, 164)[:] == AUX, "auxi output")
        else:
            require(out.name.startswith(f"baseband_{CENTER}Hz_"), "SDR++ frequency")
        require(np.array_equal(ref.read(dtype="float32"), CHANNELS), "RIFF IQ output")
    return dict(variant=variant, subtype=subtype, pairs=len(X), input=True, output=True)


def cross_sigmf(folder, fmt):
    base = folder / f"ref_{fmt}"
    data = base.with_suffix(".sigmf-data")
    payload = (CHANNELS * 32768).astype("<i2") if fmt == "ci16_le" else CHANNELS.astype("<f4")
    payload.tofile(data)
    ref = sigmffile.SigMFFile(global_info={"core:sample_rate": FS, "core:datatype": fmt})
    ref.set_global_field("core:version", "1.2.6")
    ref.add_capture(0, {"core:frequency": CENTER, "core:datetime": T0})
    ref.add_annotation(2, 8, {"core:label": "line"})
    ref.set_data_file(data)
    ref.tofile(base)
    del ref  # Release the reference memory map on Windows.
    frame = formats.read_sigmf(base)
    require(frame.center == CENTER and frame.fs == FS and np.array_equal(frame.iq, X),
            "SigMF input")
    out = formats.write_sigmf(folder / f"export_{fmt}", frame.slice(4, 1307), fmt)
    # fromfile overwrites core:version in memory with its bundled specification.
    raw = json.loads(out.read_text(encoding="utf-8"))
    validate.validate(raw)
    check = sigmffile.fromfile(out)
    require(raw["global"]["core:version"] == "1.2.6"
            and check.get_global_field("core:datatype") == fmt
            and check.get_global_field("core:sample_rate") == FS, "SigMF global")
    cap, = check.get_captures()
    ann, = check.get_annotations()
    require(cap["core:frequency"] == CENTER and cap["core:datetime"] == "2026-01-02T03:04:05.002Z",
            "SigMF capture")
    require(ann["core:sample_start"] == 0 and ann["core:sample_count"] == 6
            and ann["core:label"] == "line", "SigMF annotation")
    require(np.array_equal(check.read_samples(), X[4:1307]), "SigMF IQ output")
    return dict(datatype=fmt, input_pairs=len(X), output_pairs=1303, validated=True,
                clipped_annotation=True, shifted_utc=True)


def check_local_wav(path):
    """Read-only comparison. Never retain IQ, filename, frequency, date or directory."""
    size = path.stat().st_size
    if size > 2**32 + 7:
        with path.open("rb") as f:
            require(f.read(4) == b"RIFF", "expected RIFF")
        try:
            next(formats.iter_wav(path))
        except ValueError as exc:
            require("32 bits" in str(exc), "oversize RIFF diagnosis")
            return dict(rejected="RIFF > 32 bits", pairs_compared=0)
        raise AssertionError("oversize RIFF was accepted")
    total = 0
    digest = hashlib.sha256()
    with sf.SoundFile(path) as ref:
        require(ref.channels == 2 and ref.subtype in ("FLOAT", "PCM_16"), "local profile")
        variant, center_checked = None, False
        for b in formats.iter_wav(path):
            variant = b.source
            require(b.first == total and b.fs == ref.samplerate, "local timing")
            if variant == "SDR++":
                centers = re.findall(r"(\d+)Hz", path.name)
                require(len(centers) == 1 and int(centers[0]) == b.center, "local nominal center")
                center_checked = True
            rows = ref.read(b.count, dtype="float32", always_2d=True)
            require(np.array_equal(b.iq.real, rows[:, 0]) and np.array_equal(b.iq.imag, rows[:, 1]),
                    "local I/Q")
            digest.update(rows.astype("<f4", copy=False).tobytes())
            total += b.count
        require(total == ref.frames, "local pair count")
        return dict(profile=variant, application_unverified=True, subtype=ref.subtype,
                    sample_rate=ref.samplerate, pairs_compared=total, equal=True,
                    center_matches_filename=center_checked, channels_f32le_sha256=digest.hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wav", type=Path, action="append", default=[])
    args = parser.parse_args()
    report = {"references": {"soundfile": sf.__version__, "libsndfile": sf.__libsndfile_version__,
                             "sigmf": sigmf.__version__, "bundled_spec": sigmf.__specification__},
              "synthetic": {"wav": [], "sigmf": []}, "local_files": []}
    (ROOT / ".local").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".local") as tmp:
        folder = Path(tmp)
        for fmt, subtype in (("ci16_le", "PCM_16"), ("cf32_le", "FLOAT")):
            for variant in ("HDSDR", "SDR++"):
                report["synthetic"]["wav"].append(cross_wav(folder, variant, fmt, subtype))
            report["synthetic"]["sigmf"].append(cross_sigmf(folder, fmt))
    for path in args.wav:
        try:
            report["local_files"].append(check_local_wav(path))
        except Exception as exc:
            raise SystemExit(f"Échec du contrôle WAV local ({type(exc).__name__})") from None
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
