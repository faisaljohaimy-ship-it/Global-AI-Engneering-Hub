"""Replay Z3 allocation checks on private synthetic fixtures."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parent.parent
CHECKER = ROOT / "tools" / "z3-bounded-allocation" / "check.py"
VERSION = "5.5.0.0"


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def encode(demands, capacities, expected):
    return json.dumps({"demands": demands, "capacities": capacities, "expected": expected}).encode()


def run(wheel, workspace, entry, code, expected):
    result = subprocess.run([
        sys.executable, "-I", "-B", str(CHECKER), "--wheel", str(wheel),
        "--workspace", str(workspace), "--fixture", entry,
    ], capture_output=True, check=False, timeout=15)
    if result.returncode != code or result.stderr:
        raise AssertionError((entry, result.returncode, result.stdout, result.stderr))
    report = json.loads(result.stdout)
    if any(report.get(key) != value for key, value in expected.items()):
        raise AssertionError((entry, report, expected))
    return {"exit": code, "report": report, "stdout_sha256": hashlib.sha256(result.stdout).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    args = parser.parse_args()
    wheel = args.wheel.resolve(strict=True)
    cases = {}
    with TemporaryDirectory() as directory:
        temporary = Path(directory)
        workspace = temporary / "fixtures"
        workspace.mkdir()
        (workspace / "nested").mkdir()
        files = {
            "nested/fit.json": encode([3, 3, 2], [5, 3], "sat"),
            "infeasible.json": encode([3, 3, 2], [4, 4], "unsat"),
            "mismatch.json": encode([3, 3, 2], [4, 4], "sat"),
            "edge.json": encode([64], [64], "sat"),
            "bool.json": encode([True], [64], "sat"),
            "float.json": encode([1.0], [64], "sat"),
            "empty.json": encode([], [64], "sat"),
            "too-many.json": encode([1] * 9, [64], "sat"),
            "too-large.json": encode([65], [64], "sat"),
            "unknown.json": encode([1], [64], "unknown"),
            "duplicate.json": b'{"demands":[1],"demands":[2],"capacities":[64],"expected":"sat"}',
            "nonfinite.json": b'{"demands":[NaN],"capacities":[64],"expected":"sat"}',
            "script.json": b'{"demands":[1],"capacities":[64],"expected":"sat","script":"(check-sat)"}',
            "too-long.json": b" " * 4097,
            "invalid-utf8.json": b"\xff",
        }
        for entry, payload in files.items():
            (workspace / entry).write_bytes(payload)
        (temporary / "outside.json").write_bytes(encode([1], [1], "sat"))
        (workspace / "symlink.json").symlink_to(temporary / "outside.json")
        (workspace / "symlink-dir").symlink_to(temporary, target_is_directory=True)
        (workspace / "hardlink.json").hardlink_to(temporary / "outside.json")
        os.mkfifo(workspace / "named-pipe.json")
        before = {entry: digest(workspace / entry) for entry in files}
        sat = {"actual": "sat", "expected": "sat", "status": "matched", "witness_validated": True,
               "version": VERSION, "items": 3, "bins": 2}
        unsat = {"actual": "unsat", "expected": "unsat", "status": "matched", "witness_validated": False,
                 "version": VERSION, "items": 3, "bins": 2}
        cases["fit"] = run(wheel, workspace, "nested/fit.json", 0, sat)
        cases["equal_aggregate_but_unplaceable"] = run(wheel, workspace, "infeasible.json", 0, unsat)
        cases["deliberate_expectation_mismatch"] = run(wheel, workspace, "mismatch.json", 1,
                                                        {**unsat, "expected": "sat", "status": "allocation-mismatch"})
        cases["upper_bound_single_bin"] = run(wheel, workspace, "edge.json", 0, {**sat, "items": 1, "bins": 1})
        invalid = (*files.keys(), "../outside.json", "symlink.json", "symlink-dir/outside.json", "hardlink.json",
                   "named-pipe.json", str(temporary / "outside.json"))
        for entry in invalid[4:]:
            label = "absolute_outside" if Path(entry).is_absolute() else entry
            cases[label] = run(wheel, workspace, entry, 2, {"status": "refused"})
        bogus = temporary / "wrong.whl"
        bogus.write_bytes(b"not the reviewed wheel")
        cases["wrong_wheel"] = run(bogus, workspace, "nested/fit.json", 2,
                                  {"status": "refused", "reason": "wheel digest does not match the reviewed solver"})
        replay = run(wheel, workspace, "nested/fit.json", 0, sat)
        if replay != cases["fit"] or before != {entry: digest(workspace / entry) for entry in files}:
            raise AssertionError("fixture digest or deterministic replay changed")
    print(json.dumps({"status": "passed", "version": VERSION, "cases": cases, "inputs_unchanged": True,
                      "repeatable": True, "wheel_sha256": digest(wheel)}, sort_keys=True))


if __name__ == "__main__":
    main()
