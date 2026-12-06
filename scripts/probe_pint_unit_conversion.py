"""Replay decimal Pint conversion and dimensionality checks offline."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECK = Path(__file__).resolve().parents[1] / "tools/pint-unit-conversion/check.py"


def fixture(value="250.1250", source="centimeter", target="meter", outcome="converted", expected="2.50125"):
    return {"value": value, "from_unit": source, "to_unit": target,
            "expected": {"outcome": outcome, "value": expected}}


def run(workspace, filename):
    result = subprocess.run(
        [sys.executable, "-I", "-B", CHECK, workspace, filename], capture_output=True,
        text=True, timeout=8, check=False,
        env={"HOME": str(workspace.parent), "TMPDIR": str(workspace.parent), "LANG": "C.UTF-8"},
    )
    return {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}


def probe():
    cases = {}
    with TemporaryDirectory(prefix="pint-unit-fixtures-") as folder:
        root = Path(folder)
        workspace = root / "fixtures"
        workspace.mkdir()
        path = workspace / "fixture.json"
        cases_spec = (
            ("decimal_length", fixture(expected="2.501250"), 0, "converted", "2.50125"),
            ("signed_mass", fixture("-1750", "gram", "kilogram", expected="-1.75"), 0, "converted", "-1.75"),
            ("duration", fixture("1250", "millisecond", "second", expected="1.25"), 0, "converted", "1.25"),
            ("smallest_scale", fixture("0.000001", "centimeter", "kilometer", expected="0.00000000001"), 0,
             "converted", "0.00000000001"),
            ("largest_scale", fixture("999999.999999", "kilometer", "centimeter", expected="99999999999.9"), 0,
             "converted", "99999999999.9"),
            ("signed_zero", fixture("-0.000", "kilometer", "centimeter", expected="0"), 0, "converted", "0"),
            ("incompatible_dimensions", fixture("1", "meter", "second", "incompatible", None), 0,
             "incompatible", None),
            ("wrong_value", fixture(expected="2.502"), 1, "converted", "2.50125"),
            ("wrong_dimensionality_expectation", fixture("1", "gram", "second", expected="1"), 1,
             "incompatible", None),
            ("arbitrary_expression", fixture("2 * 60"), 2, None, None),
            ("compound_unit", fixture(source="meter / second"), 2, None, None),
            ("custom_definition", {**fixture(), "define": "quantity = 3 * meter"}, 2, None, None),
            ("scientific_notation", fixture("1e-4"), 2, None, None),
            ("boolean_value", fixture(True), 2, None, None),
            ("outside_decimal_range", fixture("1000000"), 2, None, None),
            ("incompatible_with_value", fixture("1", "meter", "second", "incompatible", "0"), 2,
             None, None),
        )
        for key, data, code, outcome, value in cases_spec:
            raw = json.dumps(data).encode()
            path.write_bytes(raw)
            case = run(workspace, path.name)
            assert path.read_bytes() == raw
            assert case["exit"] == code, (key, case)
            if code in (0, 1):
                assert (case["report"]["outcome"], case["report"]["value"]) == (outcome, value), (key, case)
            else:
                assert case["report"] is None, (key, case)
            cases[key] = case
        path.write_text('{"value":"1","value":"2"}', encoding="utf-8")
        cases["duplicate_key"] = run(workspace, path.name)
        path.write_text(" " * 2049, encoding="utf-8")
        cases["oversize_fixture"] = run(workspace, path.name)
        outside = root / "outside.json"
        outside.write_text(json.dumps(fixture()), encoding="utf-8")
        (workspace / "linked.json").symlink_to(outside)
        (workspace / "linked_directory").symlink_to(root, target_is_directory=True)
        os.link(outside, workspace / "hardlink.json")
        os.mkfifo(workspace / "pipe.json")
        for name, candidate in (
            ("outside", "../outside.json"), ("absolute", outside), ("symlink", "linked.json"),
            ("directory_symlink", "linked_directory/outside.json"), ("hardlink", "hardlink.json"),
            ("fifo", "pipe.json"),
        ):
            cases[name] = run(workspace, candidate)
        assert all(cases[key] == {"exit": 2, "report": None} for key in (
            "duplicate_key", "oversize_fixture", "outside", "absolute",
            "symlink", "directory_symlink", "hardlink", "fifo",
        )), cases
    return {"status": "passed", "version": "0.26.2", "cases": cases}


if __name__ == "__main__":
    print(json.dumps(probe(), indent=2, sort_keys=True))
