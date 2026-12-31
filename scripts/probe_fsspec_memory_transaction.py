"""Exercise fsspec commit, rollback and cleanup using private synthetic fixtures."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parent.parent / "tools/fsspec-memory-transaction/check.py"
VERSION = "2026.9.0"


def encode(mode, values, created, replaced):
    return json.dumps({"outcome": mode, "bytes": values,
                       "expected": {"created": created, "replaced": replaced}}).encode()


def run(wheel, directory, filename, expected_exit, expected_fields):
    result = subprocess.run([sys.executable, "-I", "-B", str(CHECKER), "--wheel", str(wheel),
                             "--workspace", str(directory), "--fixture", filename],
                            capture_output=True, check=False, timeout=12)
    if result.returncode != expected_exit or result.stderr:
        raise AssertionError((filename, result.returncode, result.stdout, result.stderr))
    observed = json.loads(result.stdout)
    if any(observed.get(key) != value for key, value in expected_fields.items()):
        raise AssertionError((filename, observed, expected_fields))
    return {"exit": expected_exit, "report": observed, "stdout_sha256": sha256(result.stdout).hexdigest()}


def fixture_hashes(workspace, names):
    return {name: sha256((workspace / name).read_bytes()).hexdigest() for name in names}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    wheel = parser.parse_args().wheel.resolve(strict=True)
    good_common = {"version": VERSION, "before_commit_hidden": True, "independent_store": True,
                   "next_write_visible": True, "cleared": True}
    committed = {"created": True, "replaced": True}
    discarded = {"created": False, "replaced": False}
    cases = {}
    with TemporaryDirectory() as cleanup:
        directory = Path(cleanup)
        workspace = directory / "approved"
        workspace.mkdir()
        valid = {
            "commit.json": encode("commit", [0, 1, 255], True, True),
            "rollback.json": encode("rollback", [255, 0, 1], False, False),
            "wrong-commit.json": encode("commit", [12], False, True),
            "wrong-rollback.json": encode("rollback", [45], False, True),
            "max-size.json": encode("commit", list(range(16)), True, True),
        }
        invalid = {
            "mode.json": encode("simulate", [15], False, False),
            "url-as-mode.json": encode("file:///outside", [15], False, False),
            "boolean.json": encode("commit", [True], True, True),
            "out-of-range.json": encode("rollback", [256], False, False),
            "nonfinite.json": encode("commit", [float("nan")], False, False),
            "float.json": encode("commit", [10.0], True, True),
            "empty.json": encode("commit", [], True, True),
            "too-many.json": encode("commit", [1] * 17, True, True),
            "wrong-expected-type.json": encode("commit", [1], 1, True),
            "duplicate.json": b'{"outcome":"commit","outcome":"commit","bytes":[5],"expected":{"created":true,"replaced":true}}',
            "driver.json": b'{"outcome":"commit","bytes":[5],"expected":{"created":true,"replaced":true},"driver":"local"}',
            "oversized.json": b" " * 2049,
            "bad-unicode.json": b"\xff",
        }
        fixture_files = valid | invalid
        for name, raw in fixture_files.items():
            (workspace / name).write_bytes(raw)
        outside = directory / "outside.json"
        outside.write_bytes(valid["commit.json"])
        (workspace / "symlink.json").symlink_to(outside)
        (workspace / "hardlink.json").hardlink_to(outside)
        os.mkfifo(workspace / "fifo.json")
        before = fixture_hashes(workspace, fixture_files)
        cases["commit"] = run(wheel, workspace, "commit.json", 0,
                              {**good_common, "mode": "commit", "after": committed, "status": "matched"})
        cases["rollback"] = run(wheel, workspace, "rollback.json", 0,
                                {**good_common, "mode": "rollback", "after": discarded, "status": "matched"})
        cases["commit_visibility_mismatch"] = run(wheel, workspace, "wrong-commit.json", 1,
                                                   {**good_common, "after": committed, "status": "transaction-mismatch"})
        cases["rollback_visibility_mismatch"] = run(wheel, workspace, "wrong-rollback.json", 1,
                                                     {**good_common, "after": discarded, "status": "transaction-mismatch"})
        cases["largest_fixture_payload"] = run(wheel, workspace, "max-size.json", 0,
                                                 {**good_common, "after": committed, "status": "matched"})
        for name in (*invalid, "../outside.json", "symlink.json", "hardlink.json", "fifo.json", str(outside)):
            label = "absolute_outside" if Path(name).is_absolute() else name
            cases[label] = run(wheel, workspace, name, 2, {"status": "refused"})
        altered_wheel = directory / wheel.name
        shutil.copyfile(wheel, altered_wheel)
        with altered_wheel.open("r+b") as target:
            target.write(b"\x00")
        cases["modified_wheel"] = run(altered_wheel, workspace, "commit.json", 2,
                                       {"status": "refused", "reason": "artifact does not match the reviewed fsspec wheel"})
        repeated = run(wheel, workspace, "commit.json", 0, {**good_common, "status": "matched"})
        if repeated != cases["commit"] or before != fixture_hashes(workspace, fixture_files):
            raise AssertionError("replay output or original fixture bytes changed")
    print(json.dumps({"status": "passed", "version": VERSION, "cases": cases,
                      "inputs_unchanged": True, "repeatable": True, "wheel_sha256": sha256(wheel.read_bytes()).hexdigest()},
                     sort_keys=True))


if __name__ == "__main__":
    main()
