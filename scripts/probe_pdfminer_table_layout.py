"""Replay fixed synthetic PDF layout acceptance tests on the reviewed interpreter."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools/pdfminer-table-layout/check.py"
CHOSEN = ["RATE", "TAX2", "GROSS", "NET9"]
CELLS = ["top_left", "top_right", "bottom_left", "bottom_right"]


def encode(labels, variant="aligned"):
    return json.dumps({"labels": labels, "variant": variant}).encode()


def invoke(workspace, fixture, expected):
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(CHECKER), str(workspace), str(fixture)],
        capture_output=True, check=False, timeout=10,
        env={"PATH": "/usr/bin:/bin", "HOME": str(workspace)},
    )
    assert result.returncode == expected, (fixture, result.returncode, result.stderr)
    if expected == 2:
        assert not result.stdout
        assert result.stderr == b"Invalid scoped PDF layout fixture or reviewed runtime unavailable.\n"
        return {"exit": expected, "report": None}
    assert not result.stderr
    return {"exit": expected, "report": json.loads(result.stdout),
            "stdout_sha256": sha256(result.stdout).hexdigest()}


def main():
    cases = {}
    with TemporaryDirectory(prefix="f1-pdfminer-") as folder:
        root = Path(folder)
        workspace = root / "fixtures"
        workspace.mkdir()
        (workspace / "nested").mkdir()
        payloads = {
            "nested/aligned.json": encode(CHOSEN),
            "length-bound.json": encode(["A1B2C3D4", "E5F6G7H8", "I1J2K3L4", "M5N6O7P8"]),
            "swapped.json": encode(CHOSEN, "swap-top"),
            "off-grid.json": encode(CHOSEN, "off-grid"),
            "bad-variant.json": encode(CHOSEN, "rotate-any"),
            "four-required.json": encode(CHOSEN[:3]),
            "duplicate-label.json": encode(["RATE", "RATE", "GROSS", "NET9"]),
            "unicode-label.json": encode(["ضريبة", *CHOSEN[1:]]),
            "control-symbol.json": encode(["RATE)", *CHOSEN[1:]]),
            "long-label.json": encode(["NINECHARS", *CHOSEN[1:]]),
            "non-string.json": encode([True, *CHOSEN[1:]]),
            "duplicate-key.json": b'{"variant":"aligned","variant":"swap-top","labels":["A","B","C","D"]}',
            "external-pdf.json": b'{"variant":"aligned","labels":["A","B","C","D"],"file":"asset.pdf"}',
            "large.json": b" " * 513,
            "invalid-utf8.json": b"\xff",
            "asset.pdf": b"%PDF-1.4\n%%EOF\n",
        }
        for name, payload in payloads.items():
            (workspace / name).write_bytes(payload)
        outside = root / "outside.json"
        outside.write_bytes(encode(CHOSEN))
        (workspace / "linked-file.json").symlink_to(outside)
        (workspace / "linked-dir").symlink_to(root, target_is_directory=True)
        os.mkfifo(workspace / "pipe.json")
        (workspace / "hardlink.json").hardlink_to(outside)

        before = {name: (workspace / name).read_bytes() for name in payloads}
        cases["aligned"] = invoke(workspace, "nested/aligned.json", 0)
        aligned = cases["aligned"]["report"]
        assert aligned["status"] == "matched" and aligned["outside_glyphs"] == 0
        assert [aligned["cells"][key]["text"] for key in CELLS] == CHOSEN
        assert aligned["cells"]["top_left"]["bbox"] == [40.0, 115.672, 68.8, 127.672]
        cases["length_bound"] = invoke(workspace, "length-bound.json", 0)
        cases["swapped"] = invoke(workspace, "swapped.json", 1)
        swapped = cases["swapped"]["report"]
        assert swapped["status"] == "layout-mismatch" and swapped["outside_glyphs"] == 0
        assert swapped["different_cells"] == CELLS[:2]
        assert swapped["cells"]["top_left"]["text"] == "TAX2"
        cases["off_grid"] = invoke(workspace, "off-grid.json", 1)
        off_grid = cases["off_grid"]["report"]
        assert off_grid["different_cells"] == ["top_left"] and off_grid["outside_glyphs"] == 4
        assert off_grid["cells"]["top_left"] == {"text": "", "bbox": None}
        invalid = [
            *list(payloads)[4:], "linked-file.json", "linked-dir/outside.json", "pipe.json",
            "hardlink.json", "../outside.json", str(outside),
        ]
        for fixture in invalid:
            label = "absolute" if Path(fixture).is_absolute() else fixture
            cases[label] = invoke(workspace, fixture, 2)
        assert cases["aligned"] == invoke(workspace, "nested/aligned.json", 0)
        assert before == {name: (workspace / name).read_bytes() for name in payloads}
    print(json.dumps({"status": "passed", "version": "20260107", "cases": cases,
                      "inputs_unchanged": True, "repeatable": True}, sort_keys=True))


if __name__ == "__main__":
    main()
