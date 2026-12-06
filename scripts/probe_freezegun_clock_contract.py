"""Replay the offline synthetic Freezegun clock and restoration cases."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def fixture(start, seconds, end, exit_mode="normal"):
    return {"start_utc": start, "advance_seconds": seconds, "expected_utc": end, "exit_mode": exit_mode}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    runtime = parser.parse_args().runtime.resolve(strict=True)
    tool = Path(__file__).resolve().parents[1] / "tools/freezegun-clock-contract/check.py"
    accepted = {
        "ordinary_manual_advance": fixture("2026-12-05T00:10:00Z", 90, "2026-12-05T00:11:30Z"),
        "zero_advance": fixture("2026-12-05T00:10:00Z", 0, "2026-12-05T00:10:00Z"),
        "year_rollover": fixture("2026-12-31T23:59:55Z", 10, "2027-01-01T00:00:05Z"),
        "leap_day_and_exception_restore": fixture("2028-02-28T23:59:59Z", 1, "2028-02-29T00:00:00Z", "exception"),
    }
    rejected = {
        "offset_instead_of_utc_label": fixture("2026-12-05T00:10:00+00:00", 0, "2026-12-05T00:10:00Z"),
        "invalid_date": fixture("2027-02-29T00:00:00Z", 0, "2027-02-29T00:00:00Z"),
        "boolean_advance": fixture("2026-12-05T00:10:00Z", True, "2026-12-05T00:10:01Z"),
        "excessive_advance": fixture("2026-12-05T00:10:00Z", 86401, "2026-12-06T00:10:01Z"),
        "unknown_exit_mode": fixture("2026-12-05T00:10:00Z", 0, "2026-12-05T00:10:00Z", "unknown"),
    }
    results = {}
    with tempfile.TemporaryDirectory(prefix="f1-freezegun-probe-") as temporary:
        root = Path(temporary)
        workspace = root / "workspace"
        workspace.mkdir()
        source = workspace / "fixture.json"

        def invoke(label, filename=source.name, wheels=runtime):
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(tool), "--workspace", str(workspace),
                 "--runtime", str(wheels), filename],
                capture_output=True, text=True, check=False, timeout=12,
                env={"PATH": "/usr/bin:/bin", "HOME": str(root), "LC_ALL": "C.UTF-8"},
            )
            results[label] = {"exit": result.returncode,
                              "report": json.loads(result.stdout) if result.stdout else None}

        for name, values in {**accepted, **rejected}.items():
            original = json.dumps(values)
            source.write_text(original, encoding="utf-8")
            invoke(name)
            assert source.read_text(encoding="utf-8") == original, name
        mismatch = {**accepted["ordinary_manual_advance"], "expected_utc": "2026-12-05T00:11:31Z"}
        source.write_text(json.dumps(mismatch), encoding="utf-8")
        invoke("wrong_final_utc")
        original = json.dumps(accepted["ordinary_manual_advance"])
        source.write_text(original.replace('"advance_seconds":', '"advance_seconds": 1, "advance_seconds":', 1), encoding="utf-8")
        invoke("duplicate_fixture_key")
        outside = root / "outside.json"
        outside.write_text(original, encoding="utf-8")
        invoke("outside_workspace", "../outside.json")
        (workspace / "linked.json").symlink_to(outside)
        invoke("linked_fixture", "linked.json")
        os.link(outside, workspace / "hardlinked.json")
        invoke("hardlinked_fixture", "hardlinked.json")
        source.write_bytes(b" " * 2049)
        invoke("oversize_fixture")
        source.write_text(original, encoding="utf-8")
        modified = root / "modified"
        modified.mkdir()
        for file in runtime.glob("*.whl"):
            shutil.copyfile(file, modified / file.name)
        altered = modified / "freezegun-1.5.5-py3-none-any.whl"
        raw = altered.read_bytes()
        altered.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        invoke("same_size_tampered_wheel", wheels=modified)

    for name, values in accepted.items():
        row = results[name]
        assert row["exit"] == 0 and row["report"] == {
            "version": "1.5.5", "clock_scope": "UTC", "initial_utc": values["start_utc"], "initial_held": True,
            "final_utc": values["expected_utc"],
            "elapsed_ns": {key: values["advance_seconds"] * 1_000_000_000
                           for key in ("time_ns", "monotonic_ns", "perf_counter_ns")},
            "restored": True, "exception_seen": values["exit_mode"] == "exception", "matched": True,
        }, (name, row)
    mismatch = results["wrong_final_utc"]
    assert mismatch["exit"] == 1 and mismatch["report"]["matched"] is False, mismatch
    assert mismatch["report"]["final_utc"] == "2026-12-05T00:11:30Z" and mismatch["report"]["restored"] is True
    for name in (*rejected, "duplicate_fixture_key", "outside_workspace", "linked_fixture", "hardlinked_fixture",
                 "oversize_fixture", "same_size_tampered_wheel"):
        assert results[name] == {"exit": 2, "report": None}, (name, results[name])
    print(json.dumps({"status": "passed", "version": "1.5.5", "cases": results}, indent=2))


if __name__ == "__main__":
    main()
