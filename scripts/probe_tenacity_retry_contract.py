"""Replay bounded Tenacity outcomes with reviewed synthetic exceptions."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools/tenacity-retry-contract/check.py"
WHEEL = "tenacity-9.2.1-py3-none-any.whl"


def verify(wheelhouse):
    cases = {}

    def check(name, *options, code=0, wheels=wheelhouse, data=None):
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(CHECKER), "--wheels", str(wheels), *options],
            input=data, capture_output=True, check=False, timeout=12, env={"PATH": "/usr/bin:/bin"},
        )
        assert result.returncode == code, (name, result.returncode, result.stdout, result.stderr)
        value = json.loads(result.stdout) if result.stdout else None
        if code == 2:
            assert (value and value["status"] == "refused") or (not value and b"error:" in result.stderr), name
            cases[name] = {"exit": code, "report": {"status": "refused"}}
        else:
            assert not result.stderr and value, name
            cases[name] = {"exit": code, "report": value}
        return value

    scenarios = (
        ("recover", [1, 2, 3], [250, 500], "ready"),
        ("exhaust", [1, 2, 3, 4], [250, 500, 750], "retry-budget-exhausted"),
        ("permanent", [1], [], "permanent-error-propagated"),
    )
    for scenario, attempts, delays, outcome in scenarios:
        options = ("--scenario", scenario, "--expected-attempts", str(len(attempts)))
        actual = check(scenario, *options)
        assert actual == {
            "attempts": attempts, "network_interfaces": ["lo"], "outcome": outcome,
            "scenario": scenario, "scheduled_delays_ms": delays, "status": "matched", "version": "9.2.1",
        }, actual
        wrong = "2" if len(attempts) == 1 else "1"
        mismatch = check(f"{scenario}_wrong_attempts", *options[:-1], wrong, code=1)
        assert mismatch == {**actual, "status": "retry-contract-mismatch"}
    recover = ("--scenario", "recover", "--expected-attempts", "3")
    assert check("stdin_ignored", *recover, data=b'{"attempts":999}') == cases["recover"]["report"]
    for name, options in (
        ("external_scenario_rejected", ("--scenario", "external", "--expected-attempts", "3")),
        ("unbounded_attempts_rejected", ("--scenario", "recover", "--expected-attempts", "999")),
        ("caller_function_rejected", (*recover, "--function", "fixture")),
        ("real_wait_override_rejected", (*recover, "--wait", "1")),
        ("option_abbreviation_rejected", ("--scen", "recover", "--expected-attempts", "3")),
    ):
        check(name, *options, code=2)

    with TemporaryDirectory(prefix="f1-tenacity-probe-") as folder:
        root = Path(folder)
        original = wheelhouse / WHEEL
        staged = root / WHEEL
        raw = original.read_bytes()
        staged.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        report = check("changed_wheel_rejected", *recover, wheels=root, code=2)
        assert report["reason"] == "Wheel differs from the reviewed SHA-256"
        staged.unlink()
        staged.symlink_to(original)
        check("symlink_wheel_rejected", *recover, wheels=root, code=2)
        staged.unlink()
        backing = root / "backing.whl"
        backing.write_bytes(raw)
        staged.hardlink_to(backing)
        check("hardlink_wheel_rejected", *recover, wheels=root, code=2)
        staged.unlink()
        os.mkfifo(staged)
        check("fifo_wheel_rejected", *recover, wheels=root, code=2)
    return {"status": "passed", "version": "9.2.1", "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--wheels", required=True, type=Path)
    print(json.dumps(verify(parser.parse_args().wheels.resolve(strict=True)), sort_keys=True, indent=2))
