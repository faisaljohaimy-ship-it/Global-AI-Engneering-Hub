"""Replay the fixed in-memory eviction and expiry checks offline."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools/cachetools-cache-contract/check.py"
EXPECTED = ("--lru-victim", "beta", "--ttl-first-expired", "beta")


def verify(wheels):
    cases = {}

    def call(name, arguments=EXPECTED, wheelhouse=wheels, code=0, data=None):
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(CHECKER), "--wheels", str(wheelhouse), *arguments],
            input=data, capture_output=True, check=False, timeout=12, env={"PATH": "/usr/bin:/bin"},
        )
        assert result.returncode == code, (name, result.returncode, result.stderr)
        report = json.loads(result.stdout) if result.stdout else None
        if code == 2:
            assert ((report and report["status"] == "refused")
                    or (not report and b"error:" in result.stderr)), (name, result.stderr, report)
            cases[name] = {"exit": code, "report": {"status": "refused"}}
        else:
            assert not result.stderr and report
            cases[name] = {"exit": code, "report": report}
        return report

    actual = call("lru_touch_update_and_ttl_deadlines")
    assert actual == {
        "status": "matched", "version": "8.0.5", "network_interfaces": ["lo"],
        "lru": {"retained_after_read": ["alpha", "gamma"], "read_then_evicted": ["beta"],
                "retained_after_update": ["alpha", "delta"], "update_then_evicted": ["gamma"], "within_capacity": True},
        "ttl": {"renewal_survives_original_deadline": True, "read_worked_before_deadline": True,
                "read_did_not_extend_ttl": True, "first_expired": ["beta"],
                "renewed_key_visible_before_deadline": True, "renewed_key_hidden_at_deadline": True,
                "second_expired": ["alpha"], "empty_after_both_expire": True},
    }, actual
    assert call("byte_stable_repeat") == actual
    assert call("caller_stdin_ignored", data=b'{"ttl":500,"keys":["external"]}') == actual
    for name, options in (
        ("lru_wrong_victim", ("--lru-victim", "alpha", "--ttl-first-expired", "beta")),
        ("ttl_wrong_first_expired", ("--lru-victim", "beta", "--ttl-first-expired", "alpha")),
    ):
        mismatch = call(name, options, code=1)
        assert mismatch == {**actual, "status": "cache-contract-mismatch"}, (name, mismatch)
    for name, options in (
        ("outside_synthetic_labels", ("--lru-victim", "external", "--ttl-first-expired", "beta")),
        ("caller_data_path_refused", (*EXPECTED, "--input", "test.json")),
        ("caller_policy_refused", (*EXPECTED, "--policy", "lfu")),
        ("caller_clock_refused", (*EXPECTED, "--clock", "real")),
        ("abbreviated_option_refused", ("--lru-v", "beta", "--ttl-first-expired", "beta")),
    ):
        call(name, options, code=2)
    with TemporaryDirectory(prefix="f1-cachetools-probe-") as folder:
        root = Path(folder)
        w = next(wheels.glob("cachetools-*.whl"))
        raw = w.read_bytes()
        staged = root / w.name
        staged.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        bad = call("same_size_changed_wheel_refused", wheelhouse=root, code=2)
        assert bad["reason"] == "Wheel differs from the reviewed SHA-256"
        staged.unlink()
        staged.symlink_to(w)
        call("symbolic_link_wheel_refused", wheelhouse=root, code=2)
        staged.unlink()
        backing = root / "backing.whl"
        backing.write_bytes(raw)
        staged.hardlink_to(backing)
        call("hard_link_wheel_refused", wheelhouse=root, code=2)
        staged.unlink()
        os.mkfifo(staged)
        call("fifo_wheel_refused", wheelhouse=root, code=2)
    return {"status": "passed", "version": "8.0.5", "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", required=True, type=Path)
    print(json.dumps(verify(parser.parse_args().wheels.resolve(strict=True)), sort_keys=True, indent=2))
