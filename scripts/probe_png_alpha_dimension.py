"""Prove actual low-level RGBA PNG checks with independently generated synthetic images."""

import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import zlib


SIGNATURE = bytes.fromhex("89504e470d0a1a0a")


def png_chunk(name, data):
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))


def make_png(width, height, pixels, *, alternate_rows=None):
    rows = alternate_rows if alternate_rows is not None else b"".join(
        b"\x00" + bytes(channel for pixel in pixels[row:row + width] for channel in pixel)
        for row in range(0, width * height, width)
    )
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return SIGNATURE + png_chunk(b"IHDR", header) + png_chunk(b"IDAT", zlib.compress(rows)) + png_chunk(b"IEND", b"")


def main():
    binary = sys.argv[1]
    tool = Path(__file__).resolve().parents[1] / "tools/lodepng-alpha-contract/check.py"
    clear, color = (0, 0, 0, 0), (24, 80, 200, 255)
    correct = make_png(4, 3, [clear] + [color] * 11)
    cases = (
        ("correct_icon", correct, 0, []),
        ("wrong_dimensions", make_png(5, 3, [clear] + [color] * 14), 1, ["dimensions"]),
        ("opaque_icon", make_png(4, 3, [color] * 12), 1, ["visible-artwork-and-transparent-background"]),
        ("invisible_icon", make_png(4, 3, [clear] * 12), 1, ["visible-artwork-and-transparent-background"]),
        ("truncated_png", correct[:41], 2, None),
        ("scanline_budget", make_png(4, 3, [], alternate_rows=b"\x00" * 8192), 2, None),
    )
    reports = {}
    with TemporaryDirectory(prefix="f1-png-alpha-") as workspace:
        for name, data, expected_exit, mismatches in cases:
            (Path(workspace) / "fixture.png").write_bytes(data)
            completed = subprocess.run(
                [sys.executable, str(tool), "--binary", binary, "--workspace", workspace, "--image", "fixture.png",
                 "--width", "4", "--height", "3"],
                capture_output=True, text=True, check=False, timeout=15,
            )
            report = json.loads(completed.stdout)
            assert completed.returncode == expected_exit and report.get("mismatches") == mismatches, report
            reports[name] = {"exit": completed.returncode, **report}
    assert reports["correct_icon"]["fully_transparent_pixels"] == 1
    assert reports["correct_icon"]["visible_pixels"] == 11
    print(json.dumps({"status": "passed", "fixture": "synthetic noninterlaced 8-bit RGBA PNG",
                      "cases": reports}, indent=2))


if __name__ == "__main__":
    main()
