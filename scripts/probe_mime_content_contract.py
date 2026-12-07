"""Build a one-pixel synthetic PNG and verify that MIME follows the bytes."""

import argparse
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zlib


TOOL = Path(__file__).resolve().parents[1] / "tools/debian-mime-contract/check.py"


def png_chunk(kind, data):
    payload = kind + data
    return struct.pack(">I", len(data)) + payload + struct.pack(">I", zlib.crc32(payload))


def png_bytes():
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + png_chunk(b"IDAT", zlib.compress(b"\x00\x22\x44\x66")) + png_chunk(b"IEND", b""))


def run(directory, runtime, name):
    process = subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(directory), "--runtime", str(runtime),
         "--expect", "image/png", name], capture_output=True, text=True, check=False, timeout=15,
    )
    return process.returncode, json.loads(process.stdout) if process.stdout else process.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-file-fixtures-") as tmp:
        workspace = Path(tmp) / "workspace"
        workspace.mkdir()
        (workspace / "no-extension").write_bytes(png_bytes())
        valid, image = run(workspace, args.runtime, "no-extension")
        if valid != 0 or image["observed"] != "image/png":
            raise SystemExit(f"PNG bytes were not recognized: {image}")
        (workspace / "fake.png").write_text('Plausible filename, plain text bytes.\n', encoding="utf-8")
        wrong_type, text = run(workspace, args.runtime, "fake.png")
        if wrong_type != 1 or text["observed"] != "text/plain":
            raise SystemExit(f"The filename overrode the content: {text}")
        linked = workspace / "linked.png"
        linked.symlink_to(workspace / "no-extension")
        link, _ = run(workspace, args.runtime, linked.name)
        scope, error = run(workspace, args.runtime, "../outside.png")
        if link != 2 or scope != 2 or "approved workspace" not in error:
            raise SystemExit(f"File scope refusal failed: {error}")
        print(json.dumps({"status": "passed", "valid": {"exit": valid, **image},
                          "mismatched_content": {"exit": wrong_type, **text},
                          "symlink_rejected": link, "outside_workspace": scope}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
