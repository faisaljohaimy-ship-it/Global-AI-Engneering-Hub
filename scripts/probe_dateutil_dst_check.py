"""Replay the reviewed DST and scope cases against pinned offline dateutil."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


def time(local, kind, *utc):
    return {"local": local, "kind": kind, "utc": list(utc)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    args = parser.parse_args()
    tool = Path(__file__).resolve().parent.parent / "tools/dateutil-dst-check/check.py"
    fixtures = {
        "new_york_transition_boundaries": {"zone": "America/New_York", "cases": [
            time("2026-03-08T01:59", "unique", "2026-03-08T06:59:00Z"),
            time("2026-03-08T02:00", "gap"),
            time("2026-03-08T02:30", "gap"),
            time("2026-03-08T03:00", "unique", "2026-03-08T07:00:00Z"),
            time("2026-11-01T01:30", "fold", "2026-11-01T05:30:00Z", "2026-11-01T06:30:00Z"),
        ]},
        "lord_howe_half_hour": {"zone": "Australia/Lord_Howe", "cases": [
            time("2026-04-05T01:45", "fold", "2026-04-04T14:45:00Z", "2026-04-04T15:15:00Z"),
            time("2026-10-04T02:15", "gap"),
            time("2026-10-04T02:30", "unique", "2026-10-03T15:30:00Z"),
        ]},
        "riyadh_ordinary_time": {"zone": "Asia/Riyadh", "cases": [
            time("2026-03-08T02:30", "unique", "2026-03-07T23:30:00Z"),
        ]},
        "berlin_future_fold": {"zone": "Europe/Berlin", "cases": [
            time("2040-10-28T02:30", "fold", "2040-10-28T00:30:00Z", "2040-10-28T01:30:00Z"),
        ]},
        "wrong_fold_expectation": {"zone": "America/New_York", "cases": [
            time("2026-11-01T01:30", "unique", "2026-11-01T06:30:00Z"),
        ]},
        "wrong_utc_expectation": {"zone": "Asia/Riyadh", "cases": [
            time("2026-03-08T02:30", "unique", "2026-03-07T22:30:00Z"),
        ]},
        "unreviewed_zone": {"zone": "Etc/UTC", "cases": [
            time("2026-03-08T02:30", "unique", "2026-03-08T02:30:00Z"),
        ]},
        "offset_in_local_time": {"zone": "Asia/Riyadh", "cases": [
            time("2026-03-08T02:30+03:00", "unique", "2026-03-07T23:30:00Z"),
        ]},
    }
    cases = {}
    with TemporaryDirectory(prefix="f1-dateutil-probe-") as temporary:
        root = Path(temporary)
        workspace = root / "workspace"
        workspace.mkdir()
        actual_fixture = workspace / "schedule.json"

        def invoke(label, name=actual_fixture.name, runtime=args.runtime):
            process = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(tool), "--workspace", str(workspace),
                 "--runtime", str(runtime), name],
                capture_output=True, text=True, timeout=12, check=False,
                env={"PATH": "/usr/bin:/bin", "HOME": str(root), "LC_ALL": "C.UTF-8"},
            )
            cases[label] = {"exit": process.returncode, "report": json.loads(process.stdout) if process.stdout else None}

        for name, fixture in fixtures.items():
            original = json.dumps(fixture)
            actual_fixture.write_text(original, encoding="utf-8")
            invoke(name)
            assert actual_fixture.read_text(encoding="utf-8") == original, name

        original = json.dumps(fixtures["riyadh_ordinary_time"])
        actual_fixture.write_text(original.replace('"zone":', '"zone": "Asia/Riyadh", "zone":', 1), encoding="utf-8")
        invoke("duplicate_json_field")
        outside = root / "outside.json"
        outside.write_text(original, encoding="utf-8")
        invoke("outside_workspace", "../outside.json")
        (workspace / "symlink.json").symlink_to(outside)
        invoke("linked_fixture", "symlink.json")
        os.link(outside, workspace / "hardlink.json")
        invoke("hardlinked_fixture", "hardlink.json")
        tampered = root / "modified"
        tampered.mkdir()
        for wheel in args.runtime.glob("*.whl"):
            shutil.copyfile(wheel, tampered / wheel.name)
        with (tampered / "tzdata-2026.6-py2.py3-none-any.whl").open("ab") as file:
            file.write(b"changed fixture bytes")
        actual_fixture.write_text(original, encoding="utf-8")
        invoke("tampered_timezone_wheel", runtime=tampered)

    for name in ("new_york_transition_boundaries", "lord_howe_half_hour", "riyadh_ordinary_time", "berlin_future_fold"):
        assert cases[name]["exit"] == 0 and cases[name]["report"]["matched"] is True, (name, cases[name])
        assert cases[name]["report"]["iana"] == "2026f", (name, cases[name])
        for want, got in zip(fixtures[name]["cases"], cases[name]["report"]["observations"], strict=True):
            assert {key: got[key] for key in want} == want and got["matched"] is True, (name, got)
    assert cases["wrong_fold_expectation"]["exit"] == 1, cases["wrong_fold_expectation"]
    assert cases["wrong_fold_expectation"]["report"]["observations"][0]["kind"] == "fold"
    assert cases["wrong_utc_expectation"]["exit"] == 1, cases["wrong_utc_expectation"]
    assert cases["wrong_utc_expectation"]["report"]["observations"][0]["utc"] == ["2026-03-07T23:30:00Z"]
    for name in ("unreviewed_zone", "offset_in_local_time", "duplicate_json_field", "outside_workspace",
                 "linked_fixture", "hardlinked_fixture", "tampered_timezone_wheel"):
        assert cases[name] == {"exit": 2, "report": None}, (name, cases[name])
    print(json.dumps({"status": "passed", "version": "4.0.0", "iana": "2026f", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
