"""Replay the isolated WebSocket accept, echo and rejection contract."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parent.parent / "tools/websocket-loopback-contract/check.py"
VERSION = "17.4"


def fixture(values, expected):
    return json.dumps({"bytes": values, "expected": expected}).encode()


def run(wheel, workspace, name, expected_exit, expected_fields):
    result = subprocess.run([sys.executable, "-I", "-B", str(CHECKER), "--workspace", str(workspace),
                             "--wheel", str(wheel), "--fixture", name], capture_output=True, check=False, timeout=12)
    if result.returncode != expected_exit or result.stderr:
        raise AssertionError((name, result.returncode, result.stdout, result.stderr))
    actual = json.loads(result.stdout)
    if any(actual.get(key) != value for key, value in expected_fields.items()):
        raise AssertionError((name, actual, expected_fields))
    return {"exit": expected_exit, "report": actual, "stdout_sha256": sha256(result.stdout).hexdigest()}


def hashes(workspace, names):
    return {name: sha256((workspace / name).read_bytes()).hexdigest() for name in names}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    wheel = parser.parse_args().wheel.resolve(strict=True)
    common = {"version": VERSION, "server_limit_bytes": 32, "loopback_only": True, "upgrade_status": 101}
    echoed = {**common, "actual": "echo", "close_code": 1000}
    rejected = {**common, "actual": "oversize", "close_code": 1009}
    cases = {}
    with TemporaryDirectory() as temporary:
        temp = Path(temporary)
        workspace = temp / "approved"
        workspace.mkdir()
        valid = {
            "binary.json": fixture([0, 128, 255], "echo"),
            "at-limit.json": fixture(list(range(32)), "echo"),
            "just-over.json": fixture(list(range(33)), "oversize"),
            "bounded-maximum.json": fixture([255] * 64, "oversize"),
            "wrong-echo.json": fixture([0] * 33, "echo"),
            "wrong-oversize.json": fixture([128], "oversize"),
        }
        invalid = {
            "endpoint.json": b'{"bytes":[2],"expected":"echo","url":"ws://other.invalid/"}',
            "mode.json": fixture([0], "connect"),
            "float.json": fixture([1.0], "echo"),
            "nonfinite.json": fixture([float("nan")], "echo"),
            "boolean.json": fixture([True], "echo"),
            "out-of-range.json": fixture([256], "echo"),
            "empty.json": fixture([], "echo"),
            "too-many.json": fixture([0] * 65, "oversize"),
            "duplicate.json": b'{"bytes":[1],"bytes":[2],"expected":"echo"}',
            "oversized.json": b" " * 2049,
            "invalid-utf8.json": b"\xff",
        }
        fixtures = valid | invalid
        for name, value in fixtures.items():
            (workspace / name).write_bytes(value)
        outside = temp / "outside.json"
        outside.write_bytes(fixture([0], "echo"))
        (workspace / "symlink.json").symlink_to(outside)
        (workspace / "hardlink.json").hardlink_to(outside)
        os.mkfifo(workspace / "fifo.json")
        initial = hashes(workspace, fixtures)
        cases["echo_exact_binary"] = run(wheel, workspace, "binary.json", 0,
                                         {**echoed, "payload_bytes": 3, "status": "matched"})
        cases["echo_at_limit"] = run(wheel, workspace, "at-limit.json", 0,
                                      {**echoed, "payload_bytes": 32, "status": "matched"})
        cases["controlled_rejection_at_33_bytes"] = run(wheel, workspace, "just-over.json", 0,
                                                        {**rejected, "payload_bytes": 33, "status": "matched"})
        cases["bounded_maximum_rejection"] = run(wheel, workspace, "bounded-maximum.json", 0,
                                                 {**rejected, "payload_bytes": 64, "status": "matched"})
        cases["wrong_echo_expectation"] = run(wheel, workspace, "wrong-echo.json", 1,
                                               {**rejected, "payload_bytes": 33, "status": "echo-expectation-mismatch"})
        cases["wrong_oversize_expectation"] = run(wheel, workspace, "wrong-oversize.json", 1,
                                                   {**echoed, "payload_bytes": 1, "status": "echo-expectation-mismatch"})
        for name in (*invalid, "../outside.json", "symlink.json", "hardlink.json", "fifo.json", str(outside)):
            label = "absolute_outside" if Path(name).is_absolute() else name
            cases[label] = run(wheel, workspace, name, 2, {"status": "refused"})
        altered = temp / wheel.name
        shutil.copyfile(wheel, altered)
        with altered.open("r+b") as target:
            target.write(b"\x00")
        cases["wrong_wheel"] = run(altered, workspace, "binary.json", 2,
                                   {"status": "refused", "reason": "artifact does not match the reviewed websockets wheel"})
        repeat = run(wheel, workspace, "binary.json", 0, {**echoed, "status": "matched"})
        if repeat != cases["echo_exact_binary"] or initial != hashes(workspace, fixtures):
            raise AssertionError("fixture inputs or the repeated observation changed")
    print(json.dumps({"status": "passed", "version": VERSION, "cases": cases, "inputs_unchanged": True,
                      "repeatable": True, "wheel_sha256": sha256(wheel.read_bytes()).hexdigest()}, sort_keys=True))


if __name__ == "__main__":
    main()
