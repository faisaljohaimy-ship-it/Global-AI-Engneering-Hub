"""Replay the fixed JSON Patch contract in a reviewed Python environment."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools/jsonpatch-atomic-contract/check.py"


def fixture(document, patch, outcome, expected):
    return {"document": document, "patch": patch, "expected": {"outcome": outcome, "document": expected}}


def main():
    before = {"jobs": ["one", "two"], "flags": {"ready": False, "x/y": "keep", "~key": "erase"}}
    operations = [
        {"op": "test", "path": "/flags/x~1y", "value": "keep"},
        {"op": "add", "path": "/jobs/-", "value": "three"},
        {"op": "replace", "path": "/flags/ready", "value": True},
        {"op": "move", "from": "/jobs/0", "path": "/jobs/2"},
        {"op": "copy", "from": "/flags/x~1y", "path": "/copy"},
        {"op": "remove", "path": "/flags/~0key"},
    ]
    changed = {"jobs": ["two", "three", "one"], "flags": {"ready": True, "x/y": "keep"}, "copy": "keep"}
    applied = fixture(before, operations, "applied", changed)
    typed = {"jobs": ["first"], "flag": True}
    rollback = fixture(typed, [
        {"op": "add", "path": "/jobs/-", "value": "tentative"},
        {"op": "test", "path": "/flag", "value": 1},
        {"op": "add", "path": "/after-failure", "value": "unreachable"},
    ], "test-failed", typed)
    array = [{"id": 1}, {"id": 2}]
    conflict = fixture(array, [{"op": "remove", "path": "/0"},
                               {"op": "replace", "path": "/2", "value": {"id": 9}}], "conflict", array)
    cases = {}
    with TemporaryDirectory(prefix="gaie-jsonpatch-probe-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()

        def run(name, filename):
            completed = subprocess.run(
                [sys.executable, "-I", "-B", TOOL, workspace, filename],
                env={"HOME": folder, "LANG": "C.UTF-8"}, text=True, capture_output=True, timeout=8, check=False,
            )
            cases[name] = {"exit": completed.returncode,
                           "report": json.loads(completed.stdout) if completed.stdout else None}

        fixtures = {
            "all_rfc_operations": applied,
            "test_failure_rolls_back": rollback,
            "conflict_rolls_back": conflict,
            "unexpected_applied_document": fixture(before, operations, "applied", before),
            "unexpected_rollback_document": fixture(typed, rollback["patch"], "test-failed", {}),
            "root_mutation_refused": fixture(before, [{"op": "remove", "path": ""}], "conflict", before),
            "copy_amplification_refused": fixture(before, operations + [operations[-2]], "applied", changed),
        }
        for name, body in fixtures.items():
            filename = f"{name}.json"
            encoded = json.dumps(body).encode("utf-8")
            (workspace / filename).write_bytes(encoded)
            run(name, filename)
            assert (workspace / filename).read_bytes() == encoded, name

        outside = Path(folder) / "outside.json"
        outside.write_text(json.dumps(applied), encoding="utf-8")
        (workspace / "alias.json").symlink_to(outside)
        os.link(outside, workspace / "hardlink.json")
        (workspace / "duplicate.json").write_text('{"document":{},' + json.dumps(applied)[1:], encoding="utf-8")
        overflow = json.dumps(fixture({"n": float("inf")}, operations, "applied", changed)).replace("Infinity", "1e400")
        (workspace / "overflow.json").write_text(overflow, encoding="utf-8")
        for name, filename in (("traversal_refused", "../outside.json"), ("symlink_refused", "alias.json"),
                               ("hardlink_refused", "hardlink.json"), ("duplicate_refused", "duplicate.json"),
                               ("overflow_number_refused", "overflow.json")):
            run(name, filename)

    assert cases["all_rfc_operations"]["exit"] == 0, cases
    assert cases["all_rfc_operations"]["report"]["outcome"] == "applied", cases
    assert cases["all_rfc_operations"]["report"]["before_sha256"] != cases["all_rfc_operations"]["report"]["result_sha256"], cases
    for name, outcome in (("test_failure_rolls_back", "test-failed"), ("conflict_rolls_back", "conflict")):
        assert cases[name]["exit"] == 0 and cases[name]["report"]["outcome"] == outcome, cases
        assert cases[name]["report"]["rollback_verified"] is True, cases
        assert cases[name]["report"]["before_sha256"] == cases[name]["report"]["result_sha256"], cases
    for name in ("unexpected_applied_document", "unexpected_rollback_document"):
        assert cases[name]["exit"] == 1 and cases[name]["report"]["matched"] is False, cases
    for name in (case for case in cases if case.endswith("_refused")):
        assert cases[name] == {"exit": 2, "report": None}, cases
    print(json.dumps({"status": "passed", "version": "1.48", "cases": cases}, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
