"""Replay fixed-command Hyperfine sample-count acceptance offline."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools/hyperfine-fixed-benchmark/check.py"
BINARY_SHA256 = "eaec69afd9cf7edb2ff1f84af0e8f2d47903f2f956301cd42a80b66a3f629296"


def probe(binary, root):
    workspace = root / "fixtures"
    workspace.mkdir()
    path = workspace / "fixture.json"
    cases = {}

    def invoke(label, code, status, *, filename=path.name, executable=binary, directory=workspace):
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(CHECKER), "--hyperfine", str(executable),
             "--workspace", str(directory), filename],
            capture_output=True, check=False, timeout=10, env={"PATH": "/usr/bin:/bin"},
        )
        report = json.loads(result.stdout)
        assert not result.stderr, (label, result.stderr)
        assert (result.returncode, report["status"]) == (code, status), (label, result.returncode, report)
        cases[label] = {"exit": result.returncode, **report}
        return report

    def fixture(label, raw, code=2, status="refused"):
        path.write_bytes(raw)
        report = invoke(label, code, status)
        assert path.read_bytes() == raw
        return report

    for label, runs, expected in (("lower_bound", 2, 2), ("ordinary", 3, 3), ("upper_bound", 6, 6),
                                  ("controlled_count_mismatch", 3, 4), ("ordinary_repeated", 3, 3)):
        raw = json.dumps({"runs": runs, "expected_runs": expected}).encode()
        matched = runs == expected
        report = fixture(label, raw, int(not matched), "matched" if matched else "mismatch")
        assert report == {"status": "matched" if matched else "mismatch", "version": "2.0.0",
                          "workload": "fixed-byte-count", "requested_runs": runs, "observed_runs": runs,
                          "expected_runs": expected, "fixture_bytes": 4096}, (label, report)
    assert cases["ordinary"] == cases["ordinary_repeated"]
    for label, data in (
        ("shell_override_refused", {"runs": 3, "expected_runs": 3, "shell": "sh"}),
        ("setup_override_refused", {"runs": 3, "expected_runs": 3, "setup": "fixture"}),
        ("cleanup_override_refused", {"runs": 3, "expected_runs": 3, "cleanup": "fixture"}),
        ("command_override_refused", {"runs": 3, "expected_runs": 3, "command": "fixture"}),
        ("export_override_refused", {"runs": 3, "expected_runs": 3, "export_json": "fixture"}),
        ("boolean_count_refused", {"runs": True, "expected_runs": 3}),
        ("float_count_refused", {"runs": 3.0, "expected_runs": 3}),
        ("flag_like_count_refused", {"runs": "--shell=sh", "expected_runs": 3}),
        ("too_many_runs_refused", {"runs": 7, "expected_runs": 3}),
        ("too_few_runs_refused", {"runs": 1, "expected_runs": 3}),
    ):
        fixture(label, json.dumps(data).encode())
    fixture("duplicate_key_refused", b'{"runs":2,"runs":3,"expected_runs":3}')
    fixture("oversized_input_refused", b" " * 513)
    fixture("invalid_utf8_refused", b"\x80")
    outside = root / "outside.json"
    raw = b'{"runs":3,"expected_runs":3}'
    outside.write_bytes(raw)
    path.write_bytes(raw)
    (workspace / "linked.json").symlink_to(outside)
    (workspace / "hardlinked.json").hardlink_to(outside)
    os.mkfifo(workspace / "pipe.json")
    linked_directory = root / "linked"
    linked_directory.symlink_to(workspace, target_is_directory=True)
    invoke("parent_refused", 2, "refused", filename="../outside.json")
    invoke("absolute_refused", 2, "refused", filename=str(outside))
    invoke("fixture_symlink_refused", 2, "refused", filename="linked.json")
    invoke("workspace_symlink_refused", 2, "refused", directory=linked_directory)
    invoke("hardlink_refused", 2, "refused", filename="hardlinked.json")
    invoke("fifo_refused", 2, "refused", filename="pipe.json")
    assert outside.read_bytes() == raw
    forged = root / "same-size-bad-binary"
    data = binary.read_bytes()
    forged.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    report = invoke("same_size_binary_refused", 2, "refused", executable=forged)
    assert report["reason"] == "Hyperfine does not match the reviewed static release"
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hyperfine", type=Path)
    binary = parser.parse_args().hyperfine.resolve(strict=True)
    assert sha256(binary.read_bytes()).hexdigest() == BINARY_SHA256
    with TemporaryDirectory(prefix="f1-hyperfine-test-") as folder:
        cases = probe(binary, Path(folder))
    print(json.dumps({"status": "passed", "version": "2.0.0", "binary_sha256": BINARY_SHA256,
                      "cases": cases}, sort_keys=True))


if __name__ == "__main__":
    main()
