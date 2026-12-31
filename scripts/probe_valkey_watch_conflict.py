"""Measure Valkey WATCH/EXEC with two synthetic local-only clients."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    server, library = (Path(argument).absolute() for argument in sys.argv[1:])
    tool = Path(__file__).resolve().parent.parent / "tools/valkey-watch-conflict/check.py"
    with TemporaryDirectory(prefix="gaie-valkey-watch-probe-") as folder:
        wrong_binary = Path(folder) / "wrong-server"
        wrong_binary.write_bytes(b"unreviewed")
        scenarios = {
            "isolated_commit": (server, "isolated", "commit"),
            "watched_conflict": (server, "conflict", "abort"),
            "mismatched_expectation": (server, "conflict", "commit"),
            "invalid_scenario": (server, "unsupported", "commit"),
            "unverified_server": (wrong_binary, "isolated", "commit"),
        }
        cases = {}
        for name, (binary, scenario, expectation) in scenarios.items():
            result = subprocess.run(
                [sys.executable, "-I", "-B", tool, "--server", binary, "--liblzf", library,
                 "--scenario", scenario, "--expect", expectation],
                text=True, capture_output=True, check=False, timeout=10, env={"HOME": folder, "LANG": "C.UTF-8"},
            )
            cases[name] = {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}

    commit = cases["isolated_commit"]
    conflict = cases["watched_conflict"]
    assert commit["exit"] == 0 and commit["report"]["actual"] == "commit" and commit["report"]["result_written"], cases
    assert conflict["exit"] == 0 and conflict["report"]["actual"] == "abort" and not conflict["report"]["result_written"], cases
    assert cases["mismatched_expectation"]["exit"] == 1, cases
    assert cases["mismatched_expectation"]["report"] == {**conflict["report"], "expect": "commit"}, cases
    for outcome in (commit, conflict):
        assert outcome["report"]["transport"] == "private-unix-socket"
        assert outcome["report"]["tcp_listeners"] == 0
        assert outcome["report"]["concurrent_update_preserved"] and not outcome["report"]["persistence"]
    assert cases["invalid_scenario"] == cases["unverified_server"] == {"exit": 2, "report": None}, cases
    print(json.dumps({"status": "passed", "version": "8.1.1", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
