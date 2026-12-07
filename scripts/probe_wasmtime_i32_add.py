"""Replay the pinned Wasmtime addition contract with synthetic signed i32 values."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/wasmtime-i32-add/check.py"
RUNTIME = TOOL.with_name("runtime-lock.json")


def run_case(workspace, name, engine):
    result = subprocess.run(
        [sys.executable, "-I", "-B", TOOL, workspace, name, engine],
        capture_output=True, text=True, check=False, timeout=12,
        env={"HOME": str(workspace.parent), "TMPDIR": str(workspace.parent),
             "LANG": "C.UTF-8", "PATH": "/usr/bin:/bin"},
    )
    return {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path)
    args = parser.parse_args()
    cases = {}
    with tempfile.TemporaryDirectory(prefix="wasmtime-i32-fixtures-") as folder:
        root = Path(folder)
        workspace = root / "project"
        workspace.mkdir()
        path = workspace / "fixture.json"
        basic = {"left": 7, "right": 35, "expected": 42}
        for name, values, code, actual in (
            ("addition", basic, 0, 42),
            ("signed", {"left": -8, "right": 4, "expected": -4}, 0, -4),
            ("positive_wrap", {"left": 2147483647, "right": 1, "expected": -2147483648}, 0, -2147483648),
            ("negative_wrap", {"left": -2147483648, "right": -1, "expected": 2147483647}, 0, 2147483647),
            ("wrong_expectation", {**basic, "expected": 43}, 1, 42),
            ("i32_out_of_range", {**basic, "expected": 2147483648}, 2, None),
            ("boolean", {**basic, "left": True}, 2, None),
            ("decimal", {**basic, "left": 7.0}, 2, None),
            ("supplied_module", {**basic, "module": "external.wasm"}, 2, None),
        ):
            path.write_text(json.dumps(values), encoding="utf-8")
            cases[name] = run_case(workspace, path.name, args.engine)
            assert cases[name]["exit"] == code, (name, cases[name])
            if actual is not None:
                assert cases[name]["report"]["actual"] == actual, cases[name]
            else:
                assert cases[name]["report"] is None, cases[name]
        path.write_text('{"left":7,"right":35,"expected":42,"expected":43}', encoding="utf-8")
        cases["duplicate_key"] = run_case(workspace, path.name, args.engine)
        path.write_text(" " * 1025, encoding="utf-8")
        cases["oversize"] = run_case(workspace, path.name, args.engine)
        outside = root / "outside.json"
        outside.write_text(json.dumps(basic), encoding="utf-8")
        (workspace / "linked.json").symlink_to(outside)
        (workspace / "linked_directory").symlink_to(root, target_is_directory=True)
        os.link(outside, workspace / "hardlink.json")
        os.mkfifo(workspace / "pipe.json")
        for name, candidate in (
            ("outside", "../outside.json"),
            ("absolute", outside),
            ("symlink", "linked.json"),
            ("directory_symlink", "linked_directory/outside.json"),
            ("hardlink", "hardlink.json"),
            ("fifo", "pipe.json"),
        ):
            cases[name] = run_case(workspace, candidate, args.engine)
        path.write_text(json.dumps(basic), encoding="utf-8")
        substitute = root / "different-engine"
        # Same length exercises the content-pinning guard before any execution.
        with substitute.open("wb") as file:
            file.truncate(json.loads(RUNTIME.read_text(encoding="utf-8"))["executable"]["bytes"])
        cases["engine_digest"] = run_case(workspace, path.name, substitute)
        assert all(cases[name] == {"exit": 2, "report": None} for name in (
            "duplicate_key", "oversize", "outside", "absolute", "symlink", "directory_symlink",
            "hardlink", "fifo", "engine_digest",
        )), cases
        assert cases["wrong_expectation"]["report"]["status"] == "arithmetic-mismatch"
        assert not list(workspace.glob("*.wat"))

    print(json.dumps({"status": "passed", "version": "48.0.11", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
