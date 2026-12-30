"""Replay fixed Click option and usage-error fixtures offline."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools/click-option-contract/check.py"
DEFAULTS = {"click_exit": 0, "count": 2, "mode": "compact", "verbose": False, "tags": []}


def contract(fixture, expected):
    return {"fixture": fixture, "expected": expected}


def probe(wheel):
    results = {}

    def run(name, request, code, observed=None, artifact=wheel):
        data = request if isinstance(request, bytes) else json.dumps(request).encode("utf-8")
        actual = subprocess.run(
            [sys.executable, "-I", "-B", str(CHECKER), "--wheel", str(artifact)],
            input=data, capture_output=True, timeout=12, check=False,
        )
        report = json.loads(actual.stdout)
        assert actual.returncode == code, (name, actual.returncode, report)
        assert report["status"] == {0: "matched", 1: "option-contract-mismatch", 2: "refused"}[code]
        if observed is not None:
            assert report["observed"] == observed and report["version"] == "8.5.1"
            assert report["network_interfaces"] == ["lo"] and report["network_namespace_isolated"] is True
        results[name] = {"exit": code, **report}

    typed = {**DEFAULTS, "count": 4, "mode": "wide", "verbose": True, "tags": ["alpha", "beta"]}
    for fixture, expected in (
        ("defaults", DEFAULTS),
        ("typed", typed),
        ("explicit-off", {**DEFAULTS, "tags": ["عينة"]}),
        ("lower-bound", {**DEFAULTS, "count": 1}),
        ("upper-bound", {**DEFAULTS, "count": 8}),
    ):
        run(fixture, contract(fixture, expected), 0, expected)
    for fixture in ("range-error", "integer-error", "choice-error", "missing-value"):
        expected = {"click_exit": 2, "diagnostic": fixture}
        run(fixture, contract(fixture, expected), 0, expected)
    run("mismatched-types-and-priority", contract("typed", DEFAULTS), 1, typed)
    run("mismatched-diagnostic", contract("range-error", {"click_exit": 2, "diagnostic": "choice-error"}), 1,
        {"click_exit": 2, "diagnostic": "range-error"})
    for name, request in (
        ("unknown-fixture", contract("caller-command", DEFAULTS)),
        ("caller-argv", {**contract("defaults", DEFAULTS), "argv": ["--count", "4"]}),
        ("caller-environment", {**contract("defaults", DEFAULTS), "env": {"FIXTURE": "other"}}),
        ("invalid-expected-count", contract("defaults", {**DEFAULTS, "count": True})),
        ("invalid-expected-mode", contract("defaults", {**DEFAULTS, "mode": "other"})),
        ("too-many-expected-tags", contract("typed", {**typed, "tags": ["alpha"] * 3})),
        ("missing-expected-option", contract("defaults", {"click_exit": 0})),
        ("unknown-expected-usage", contract("missing-value", {"click_exit": 2, "diagnostic": "other"})),
        ("duplicate-json", b'{"fixture":"typed","fixture":"defaults","expected":{}}'),
        ("invalid-json", b'{"fixture":'),
        ("oversized-json", b" " * 2049),
    ):
        run(name, request, 2)
    with TemporaryDirectory(prefix="f1-click-probe-") as temporary:
        altered = Path(temporary) / wheel.name
        altered.write_bytes(wheel.read_bytes() + b"modified")
        run("altered-wheel", contract("defaults", DEFAULTS), 2, artifact=altered)
        altered.unlink()
        altered.symlink_to(wheel)
        run("linked-wheel", contract("defaults", DEFAULTS), 2, artifact=altered)
    return {"status": "passed", "cases": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    print(json.dumps(probe(parser.parse_args().wheel.resolve(strict=True)), ensure_ascii=False, indent=2))
