"""Verify ordered CSS declarations using synthetic layout tokens only."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools" / "css-declaration-contract" / "check.py"
RTL = {
    "css": "DIRECTION: rtl; margin-inline-start: .5rem !important; --Accent: #246",
    "expected": [
        {"name": "direction", "value": "rtl", "important": False},
        {"name": "margin-inline-start", "value": ".5rem", "important": True},
        {"name": "--Accent", "value": "#246", "important": False},
    ],
}


def probe(wheels):
    fixtures = (
        ("rtl_logical_declarations", RTL, 0),
        ("missing_important", {**RTL, "css": RTL["css"].replace("!important", "")}, 1),
        ("order_changed", {**RTL, "expected": list(reversed(RTL["expected"]))}, 1),
        ("custom_property_case_changed", {**RTL, "css": RTL["css"].replace("--Accent", "--accent")}, 1),
        ("layout_value_changed", {**RTL, "css": RTL["css"].replace(".5rem", "1rem")}, 1),
        ("literal_fallback_order", {
            "css": "display: block; display: grid;",
            "expected": [{"name": "display", "value": value, "important": False} for value in ("block", "grid")],
        }, 0),
        ("mixed_literal_list", {
            "css": "font-family: system-ui, sans-serif;",
            "expected": [{"name": "font-family", "value": "system-ui, sans-serif", "important": False}],
        }, 0),
        ("missing_colon", {**RTL, "css": "direction rtl;"}, 2),
        ("resource_function_refused", {**RTL, "css": "background: url(fixture.invalid);"}, 2),
        ("rule_refused", {**RTL, "css": "div { direction: rtl }"}, 2),
        ("at_rule_refused", {**RTL, "css": "@import fixture;"}, 2),
        ("empty_value_refused", {**RTL, "css": "direction: ;"}, 2),
        ("wrong_expectation_type", {**RTL, "expected": [{"name": "direction", "value": "rtl", "important": 1}]}, 2),
    )
    outcomes = {}

    def run(name, contents, expected_code, wheel_dir=wheels):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(CHECKER), "--wheels", str(wheel_dir)],
            input=contents, capture_output=True, check=False, timeout=12,
        )
        report = json.loads(result.stdout)
        assert result.returncode == expected_code, (name, result.returncode, report)
        assert report["status"] == {0: "matched", 1: "declaration-mismatch", 2: "refused"}[expected_code]
        outcomes[name] = {"exit": result.returncode, **report}
        return report

    for name, data, expected_code in fixtures:
        report = run(name, json.dumps(data).encode(), expected_code)
        if expected_code == 0:
            assert report["declarations"] == data["expected"] and report["version"] == "1.5.1"
        elif expected_code == 1:
            assert report["declarations"] != data["expected"]
    run("duplicate_json_key", b'{"css":"direction:rtl","css":"direction:ltr","expected":[]}', 2)
    run("oversized_contract", b" " * 8193, 2)
    with TemporaryDirectory(prefix="f1-css-fixture-") as temporary:
        staged = Path(temporary)
        for wheel in wheels.glob("*.whl"):
            suffix = b"unreviewed" if wheel.name.startswith("tinycss2-") else b""
            (staged / wheel.name).write_bytes(wheel.read_bytes() + suffix)
        run("tampered_wheel", json.dumps(RTL).encode(), 2, staged)
    return {"status": "passed", "cases": outcomes}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheels", type=Path)
    print(json.dumps(probe(parser.parse_args().wheels.resolve(strict=True)), indent=2))
