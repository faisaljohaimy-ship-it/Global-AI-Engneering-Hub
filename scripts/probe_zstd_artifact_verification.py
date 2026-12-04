"""Exercise Zstandard frame verification on valid and deliberately incomplete fixture data."""

import argparse
import ctypes
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/zstd-frame-artifact/check.py"
PLAINTEXT = b"synthetic build artifact\n" * 256


def make_frame(library_path, plain):
    spec = importlib.util.spec_from_file_location("zstd_frame_check", TOOL)
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    library = verifier.load_library(library_path)
    size_t = ctypes.c_size_t
    bound = verifier.bind(library, "ZSTD_compressBound", size_t, size_t)(len(plain))
    output = ctypes.create_string_buffer(bound)
    compress = verifier.bind(library, "ZSTD_compress", size_t, ctypes.c_void_p, size_t,
                             ctypes.c_char_p, size_t, ctypes.c_int)
    size = compress(output, bound, plain, len(plain), 1)
    if verifier.bind(library, "ZSTD_isError", ctypes.c_uint, size_t)(size):
        raise SystemExit("Fixture compression failed.")
    return output.raw[:size]


def run(workspace, library, digest, limit, filename="artifact.zst"):
    process = subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), "--library", str(library),
         "--sha256", digest, "--max-bytes", str(limit), filename],
        capture_output=True, text=True, check=False, timeout=10,
    )
    return process.returncode, json.loads(process.stdout) if process.stdout else process.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("library", type=Path)
    args = parser.parse_args()
    frame = make_frame(args.library, PLAINTEXT)
    digest = hashlib.sha256(PLAINTEXT).hexdigest()
    with tempfile.TemporaryDirectory(prefix="f1-zstd-fixture-") as directory:
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        file = workspace / "artifact.zst"
        file.write_bytes(frame)
        valid, receipt = run(workspace, args.library, digest, len(PLAINTEXT))
        if valid != 0 or receipt["decoded_bytes"] != len(PLAINTEXT) or len(frame) >= len(PLAINTEXT):
            raise SystemExit(f"Expected a valid compressed frame: {receipt}")
        mismatch, wrong = run(workspace, args.library, "0" * 64, len(PLAINTEXT))
        if mismatch != 1 or wrong["sha256"] != digest:
            raise SystemExit(f"Expected a mismatched digest: {wrong}")
        excessive, capped = run(workspace, args.library, digest, len(PLAINTEXT) - 1)
        if excessive != 1 or "byte limit" not in capped["reason"]:
            raise SystemExit(f"Expected an output-limit refusal: {capped}")
        file.write_bytes(frame[:-1])
        truncated, incomplete = run(workspace, args.library, digest, len(PLAINTEXT))
        if truncated != 1 or "truncated" not in incomplete["reason"]:
            raise SystemExit(f"Expected a truncated-frame refusal: {incomplete}")
        file.write_bytes(frame + frame)
        multiple, concatenated = run(workspace, args.library, digest, len(PLAINTEXT))
        if multiple != 1 or "trailing bytes" not in concatenated["reason"]:
            raise SystemExit(f"Expected a single-frame scope refusal: {concatenated}")
        file.write_bytes(make_frame(args.library, b""))
        empty, empty_receipt = run(workspace, args.library, hashlib.sha256(b"").hexdigest(), 0)
        if empty != 0 or empty_receipt["decoded_bytes"] != 0:
            raise SystemExit(f"Expected an intact empty frame: {empty_receipt}")
        outside, scope = run(workspace, args.library, digest, len(PLAINTEXT), "../outside.zst")
        if outside != 2 or "approved workspace" not in scope or sorted(p.name for p in workspace.iterdir()) != ["artifact.zst"]:
            raise SystemExit(f"File boundary or no-write check failed: {scope}")
        unreviewed = Path(directory) / "unreviewed.so"
        unreviewed.write_bytes(b"synthetic non-library bytes")
        bad_library, setup = run(workspace, unreviewed, digest, len(PLAINTEXT))
        if bad_library != 2 or "reviewed build" not in setup:
            raise SystemExit(f"Expected an unpinned library refusal: {setup}")
        print(json.dumps({"status": "passed", "positive_exit": valid, "receipt": receipt, "compressed_bytes": len(frame),
                          "digest_mismatch": mismatch, "invalid_truncated_frame": truncated, "byte_cap": excessive,
                          "concatenated_frames_rejected": multiple, "empty_frame": empty, "outside_workspace": outside,
                          "decoded_files_written": 0, "unreviewed_library": bad_library}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
