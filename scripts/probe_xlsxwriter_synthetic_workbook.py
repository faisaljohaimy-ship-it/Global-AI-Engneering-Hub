"""Replay deterministic in-memory XLSX creation and embedded format/formula checks."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


TOOL = Path(__file__).resolve().parents[1] / "tools/xlsxwriter-synthetic-workbook/check.py"
WHEEL = "xlsxwriter-3.3.5-py3-none-any.whl"
FIXTURE = {
    "synthetic_fixture": "f1-xlsxwriter-workbook-v1",
    "display": "decimal",
    "amounts": [125, -33, 2400],
    "expected": {
        "amounts": [125, -33, 2400], "formula": "SUM(A2:A4)", "formula_cache": "0",
        "header_bold": True, "number_format": "#,##0.00",
    },
}


def call(wheels, workspace, selected, exit_code, expected):
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-B", TOOL, "--wheels", wheels, "--workspace", workspace, selected],
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}, capture_output=True, check=False, timeout=10,
    )
    report = json.loads(result.stdout)
    if (result.returncode != exit_code or result.stderr
            or any(report.get(key) != value for key, value in expected.items())):
        raise RuntimeError(f"Unexpected workbook probe result {selected}: {result.returncode} {report}")
    return {"exit": result.returncode, "report": report}


def probe(wheels, workspace):
    cases = {}

    def write_case(name, fixture, exit_code, expected):
        payload = fixture if isinstance(fixture, bytes) else json.dumps(fixture, sort_keys=True).encode("utf-8")
        filename = f"{name}.json"
        path = workspace / filename
        path.write_bytes(payload)
        review = call(wheels, workspace, filename, exit_code, expected)
        if path.read_bytes() != payload:
            raise RuntimeError("Probe input was modified")
        cases[name] = {**review, "fixture_sha256": sha256(payload).hexdigest()}
        return review["report"]

    def semantic_case(name, fixture, wanted_output, fields):
        return write_case(name, fixture, int(bool(fields)), {
            "status": "mismatch" if fields else "matched", "xlsxwriter": "3.3.5",
            "network_interfaces": ["lo"], "actual": wanted_output, "mismatched_fields": fields,
        })

    expected = FIXTURE["expected"]
    baseline = semantic_case("decimal_number_format_and_formula", FIXTURE, expected, [])
    repeated = semantic_case("deterministic_repeat", FIXTURE, expected, [])
    if baseline != repeated:
        raise RuntimeError("XlsxWriter workbook bytes changed across identical runs")

    whole = {**expected, "amounts": [5], "number_format": "0", "formula": "SUM(A2:A2)"}
    semantic_case("builtin_integer_format_and_single_row",
                  {**FIXTURE, "display": "whole", "amounts": [5], "expected": whole}, whole, [])
    amounts = [-100000, 100000, 0, 17, -17, 1]
    bounded = {**expected, "amounts": amounts, "formula": "SUM(A2:A7)"}
    semantic_case("six_rows_with_boundary_amounts",
                  {**FIXTURE, "amounts": amounts, "expected": bounded}, bounded, [])

    for name, key, wrong in (
        ("wrong_formula_range", "formula", "SUM(A2:A3)"),
        ("wrong_number_format", "number_format", "0"),
        ("wrong_first_numeric_value", "amounts", [1, -33, 2400]),
        ("wrong_header_bold", "header_bold", False),
    ):
        wrong_expectation = {**expected, key: wrong}
        mismatch = semantic_case(name, {**FIXTURE, "expected": wrong_expectation}, expected, [key])
        if mismatch["workbook_sha256"] != baseline["workbook_sha256"]:
            raise RuntimeError("Changing expected results altered generated workbook bytes")

    for name, spec in {
        "marker_required": {key: val for key, val in FIXTURE.items() if key != "synthetic_fixture"},
        "unknown_display": {**FIXTURE, "display": "scientific"},
        "empty_amounts": {**FIXTURE, "amounts": []},
        "row_bound": {**FIXTURE, "amounts": list(range(7))},
        "amount_bound": {**FIXTURE, "amounts": [100001]},
        "boolean_amount": {**FIXTURE, "amounts": [True]},
        "floating_amount": {**FIXTURE, "amounts": [1.25]},
        "text_amount": {**FIXTURE, "amounts": ["19"]},
        "caller_formula_field": {**FIXTURE, "formula": "SUM(B2:B4)"},
        "outside_expected_formula_shape": {**FIXTURE, "expected": {**expected, "formula": "AVERAGE(A2:A4)"}},
        "cache_is_fixed_placeholder": {**FIXTURE, "expected": {**expected, "formula_cache": "2492"}},
        "caller_attachment_field": {**FIXTURE, "workbook_file": "selected.xlsx"},
        "malformed_json": b'{"amounts":',
        "duplicate_keys": b'{"display":"whole","display":"decimal"}',
        "oversized_fixture": b" " * 2049,
    }.items():
        write_case(name, spec, 2, {"status": "refused"})

    local = workspace / "decimal_number_format_and_formula.json"
    outside = workspace.parent / "outside.json"
    outside.write_bytes(local.read_bytes())
    (workspace / "linked.json").symlink_to(outside)
    (workspace / "hardlinked.json").hardlink_to(outside)
    os.mkfifo(workspace / "fifo.json")
    for name, filename in (
        ("parent_scope_denied", "../outside.json"),
        ("absolute_scope_denied", str(outside)),
        ("symlink_denied", "linked.json"),
        ("hardlink_denied", "hardlinked.json"),
        ("fifo_denied", "fifo.json"),
    ):
        cases[name] = call(wheels, workspace, filename, 2, {"status": "refused"})

    tampered = workspace.parent / "tampered"
    tampered.mkdir()
    raw = (wheels / WHEEL).read_bytes()
    (tampered / WHEEL).write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    cases["same_size_wheel_tamper"] = call(tampered, workspace, local.name, 2, {
        "status": "refused", "reason": "Expected the exact reviewed XlsxWriter wheel",
    })
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", type=Path, required=True)
    wheels = parser.parse_args().wheels.resolve(strict=True)
    with TemporaryDirectory(prefix="f1-xlsxwriter-probe-") as folder:
        workspace = Path(folder, "approved")
        workspace.mkdir()
        cases = probe(wheels, workspace)
    print(json.dumps({"status": "passed", "cases": cases}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
