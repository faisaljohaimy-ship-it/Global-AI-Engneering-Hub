"""Replay isolated structured-context preservation and fixture refusal cases."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECK = Path(__file__).resolve().parents[1] / "tools/structlog-context-isolation/check.py"
REQUESTS = {"alpha": "synthetic-alpha", "beta": "synthetic-beta"}
CANONICAL = {"expected_requests": REQUESTS}


def verify(wheels):
    cases = {}
    with TemporaryDirectory(prefix="f1-structlog-probe-") as folder:
        root = Path(folder)
        project = root / "workspace"
        project.mkdir()
        sample = project / "requests.json"

        def call(name, code, status, filename=sample.name, wheelhouse=wheels):
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(CHECK), "--workspace", str(project),
                 "--wheels", str(wheelhouse), filename],
                capture_output=True, check=False, timeout=12, env={"PATH": "/usr/bin:/bin"},
            )
            report = json.loads(result.stdout)
            assert not result.stderr and result.returncode == code and report["status"] == status, (name, report)
            cases[name] = {"exit": result.returncode, "report": report if code != 2 else {"status": "refused"}}
            return report

        def put(values):
            data = values if isinstance(values, bytes) else json.dumps(values).encode("utf-8")
            sample.write_bytes(data)
            return data

        accepted = put(CANONICAL)
        observed = call("two_overlapping_requests", 0, "matched")
        assert observed == {
            "status": "matched", "version": "26.1.0", "requests": REQUESTS, "network_interfaces": ["lo"],
            "checks": {
                "distinct_overlapping_requests": True, "no_request_context_before_or_after": True,
                "parent_context_unchanged": True, "parent_context_cleared": True,
                "nested_scope_isolated": True, "nested_tokens_restored": True,
            },
        }, observed
        assert call("repeat_isolation", 0, "matched") == observed and sample.read_bytes() == accepted
        mismatches = {
            "swapped_request_expectations": {"alpha": "synthetic-beta", "beta": "synthetic-alpha"},
            "collapsed_cross_request_expectation": {"alpha": "synthetic-alpha", "beta": "synthetic-alpha"},
        }
        for name, expect in mismatches.items():
            content = put({"expected_requests": expect})
            actual = call(name, 1, "isolation-mismatch")
            assert actual == {**observed, "status": "isolation-mismatch"} and sample.read_bytes() == content
        invalid = {
            "unknown_request_label": {"expected_requests": {"alpha": "external", "beta": "synthetic-beta"}},
            "missing_second_request": {"expected_requests": {"alpha": "synthetic-alpha"}},
            "invalid_value_type": {"expected_requests": {"alpha": True, "beta": "synthetic-beta"}},
            "dynamic_processor_refused": {**CANONICAL, "processors": ["arbitrary.processor"]},
            "log_path_refused": {**CANONICAL, "log_path": "/tmp/results.log"},
            "duplicate_nested_key": b'{"expected_requests":{"alpha":"synthetic-alpha","alpha":"synthetic-beta","beta":"synthetic-beta"}}',
            "invalid_utf8": b"\xff",
            "oversized_input": b" " * 513,
        }
        for name, content in invalid.items():
            put(content)
            call(name, 2, "refused")
        put(CANONICAL)
        outside = root / "outside.json"
        outside.write_bytes(accepted)
        call("outside_workspace", 2, "refused", "../outside.json")
        (project / "link.json").symlink_to(outside)
        (project / "hardlink.json").hardlink_to(outside)
        os.mkfifo(project / "pipe.json")
        call("symlink_refused", 2, "refused", "link.json")
        call("hardlink_refused", 2, "refused", "hardlink.json")
        call("fifo_refused", 2, "refused", "pipe.json")
        wrong = root / "wheelhouse"
        wrong.mkdir()
        original = next(wheels.glob("structlog-*.whl"))
        raw = original.read_bytes()
        (wrong / original.name).write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        verdict = call("same_size_wheel_tampering_refused", 2, "refused", wheelhouse=wrong)
        assert verdict["reason"] == "Wheel differs from the reviewed SHA-256"
    return {"status": "passed", "version": "26.1.0", "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", type=Path, required=True)
    print(json.dumps(verify(parser.parse_args().wheels.resolve(strict=True)), sort_keys=True, indent=2))
