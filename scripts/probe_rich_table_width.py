"""Replay the plain Rich table width contract against synthetic labels."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECK = Path(__file__).resolve().parents[1] / "tools" / "rich-table-width-contract" / "check.py"


def probe(wheels):
    mixed = [["[bold]literal[/bold]", "موعد"], ["確認", "جاهز"]]
    cases = (
        ("wide_bilingual", {"width": 55, "rows": mixed}, 0),
        ("narrow_truncation", {"width": 20, "rows": mixed}, 1),
        ("rows_kept_in_order", {"width": 36, "rows": [["First", "3"], ["Second", "2"], ["Third", "1"]]}, 0),
        ("escape_refused", {"width": 30, "rows": [["unsafe\x1b[32m", "value"]]}, 2),
        ("boundary_refused", {"width": 19, "rows": [["Label", "Value"]]}, 2),
        ("field_separator_refused", {"width": 35, "rows": [["A|B", "C"]]}, 2),
        ("too_many_rows", {"width": 40, "rows": [["A", "B"]] * 13}, 2),
    )
    outcomes = {}
    with TemporaryDirectory(prefix="f1-rich-table-probe-") as temporary:
        lab = Path(temporary)
        root = lab / "fixtures"
        root.mkdir()
        contract = root / "contract.json"

        def check(name, wheel_dir=wheels):
            completed = subprocess.run(
                [sys.executable, "-I", "-B", str(CHECK), "--wheels", str(wheel_dir),
                 "--workspace", str(root), "--contract", str(name)],
                capture_output=True, text=True, timeout=16, check=False,
            )
            return completed.returncode, json.loads(completed.stdout)

        for name, data, expected in cases:
            contract.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            snapshot = contract.read_bytes()
            result, report = check(contract.name)
            assert result == expected, (name, result, report)
            if result != 2:
                assert report["observed_width"] <= data["width"] and len(report["render_sha256"]) == 64, report
                intact = report["headers_complete"] and report["complete_rows"] == report["rows"]
                assert intact == (result == 0), report
            assert contract.read_bytes() == snapshot
            outcomes[name] = {"exit": result, **report}
        legitimate = json.dumps({"width": 55, "rows": mixed})
        outside = lab / "outside.json"
        outside.write_text(legitimate)
        (root / "link.json").symlink_to(outside)
        os.link(outside, root / "hardlink.json")
        contract.write_text(legitimate)
        tampered = lab / "tampered"
        tampered.mkdir()
        for wheel in wheels.glob("*.whl"):
            suffix = b"tampered" if wheel.name.startswith("rich-") else b""
            (tampered / wheel.name).write_bytes(wheel.read_bytes() + suffix)
        for name, filename, root_wheels in (
            ("parent_escape", "../outside.json", wheels),
            ("symlink_refused", "link.json", wheels),
            ("hardlink_refused", "hardlink.json", wheels),
            ("tampered_wheel", contract.name, tampered),
        ):
            result, report = check(filename, root_wheels)
            assert result == 2, (name, result, report)
            outcomes[name] = {"exit": result, **report}
    return {"status": "passed", "cases": outcomes, "render_target": "memory-only plain text"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheels", type=Path)
    print(json.dumps(probe(parser.parse_args().wheels.resolve(strict=True)), indent=2))
