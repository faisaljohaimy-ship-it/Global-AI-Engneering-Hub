"""Replay valid, truncated and over-budget XZ streams in private synthetic fixtures."""

import argparse
import hashlib
import json
import lzma
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/debian-xz-integrity/check.py"
DATA = b"synthetic XZ build artifact\n" * 256


def run(workspace, runtime, digest, limit, filename="sample.xz"):
    process = subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), "--runtime", str(runtime),
         "--sha256", digest, "--max-bytes", str(limit), filename],
        capture_output=True, text=True, check=False, timeout=15,
    )
    return process.returncode, json.loads(process.stdout) if process.stdout else process.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-xz-fixtures-") as directory:
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        artifact = workspace / "sample.xz"
        compressed = lzma.compress(DATA, preset=1)
        digest = hashlib.sha256(DATA).hexdigest()
        artifact.write_bytes(compressed)
        valid, observed = run(workspace, args.runtime, digest, len(DATA))
        if valid != 0 or observed["decoded_bytes"] != len(DATA) or observed["sha256"] != digest:
            raise SystemExit(f"A valid bounded XZ stream failed: {observed}")
        wrong, mismatch = run(workspace, args.runtime, "0" * 64, len(DATA))
        if wrong != 1 or mismatch["sha256"] != digest:
            raise SystemExit(f"Wrong decoded digest was accepted: {mismatch}")
        cap, limit = run(workspace, args.runtime, digest, len(DATA) - 1)
        if cap != 1 or "output exceeded" not in limit["reason"]:
            raise SystemExit(f"Decoded output exceeded its cap without refusal: {limit}")
        artifact.write_bytes(compressed[:-1])
        truncated, error = run(workspace, args.runtime, digest, len(DATA))
        if truncated != 1 or "rejected the stream" not in error["reason"]:
            raise SystemExit(f"Truncated input was accepted: {error}")
        artifact.write_bytes(lzma.compress(DATA, filters=[{"id": lzma.FILTER_LZMA2,
                                                         "dict_size": 16 * 1024 * 1024,
                                                         "mode": lzma.MODE_FAST}]))
        memory, reason = run(workspace, args.runtime, digest, len(DATA))
        if memory != 1 or "memory requirement" not in reason["reason"]:
            raise SystemExit(f"Higher decoder memory requirement was accepted: {reason}")
        scope, refused = run(workspace, args.runtime, digest, len(DATA), "../outside.xz")
        if scope != 2 or "approved workspace" not in refused or sorted(path.name for path in workspace.iterdir()) != ["sample.xz"]:
            raise SystemExit(f"Scope or no-decoded-file check failed: {refused}")
        print(json.dumps({"status": "passed", "valid": {"exit": valid, **observed}, "compressed_bytes": len(compressed),
                          "digest_mismatch": wrong, "decoded_byte_cap": cap, "truncated_input": truncated,
                          "decoder_memory_cap": memory, "outside_workspace": scope, "decoded_files_written": 0},
                         sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
