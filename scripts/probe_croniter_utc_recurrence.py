"""Replay Croniter's next UTC times, rules, bounds and controlled mismatch."""

import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


TOOL = Path(__file__).resolve().parents[1] / "tools/croniter-utc-recurrence/check.py"
WHEEL = "croniter-7.0.0-py3-none-any.whl"
BASE = {
    "synthetic_fixture": "f1-croniter-utc-v1", "start": "2024-02-28T23:59:30Z",
    "pattern": {"minute": 0, "hour": 0, "day": None},
    "expected_next": ["2024-02-29T00:00:00Z", "2024-03-01T00:00:00Z"],
}


def call(wheels, workspace, name, wanted_exit, fields):
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-B", TOOL, "--wheels", wheels, "--workspace", workspace, name],
        capture_output=True, check=False, timeout=12, env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
    )
    report = json.loads(result.stdout)
    if result.returncode != wanted_exit or result.stderr or any(report.get(key) != value for key, value in fields.items()):
        raise RuntimeError(f"Unexpected recurrence result {name}: {result.returncode} {report}")
    return {"exit": result.returncode, "report": report}


def expectation(name, start, minute, hour, day, actual):
    fixture = {**BASE, "start": start, "pattern": {"minute": minute, "hour": hour, "day": day}, "expected_next": actual}
    return name, fixture


def utc_oracle(anchor, minute, hour, day, total):
    """Independent standard-library walk over calendar dates for our fixed pattern grammar."""
    start = datetime.fromisoformat(anchor)
    occurrences = []
    for offset in range(371):
        date = (start + timedelta(days=offset)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        if date <= start:
            continue
        if day is not None:
            if "weekday" in day and date.isoweekday() % 7 != day["weekday"]:
                continue
            if "month_day" in day and date.day != day["month_day"]:
                continue
        occurrences.append(date.isoformat(timespec="seconds").replace("+00:00", "Z"))
        if len(occurrences) == total:
            return occurrences
    raise RuntimeError("Oracle found no bounded recurrence")


def probe(wheels, workspace):
    cases = {}

    def fixture(name, document, code, wanted):
        data = document if isinstance(document, bytes) else json.dumps(document, sort_keys=True).encode()
        filename = f"{name}.json"
        target = workspace / filename
        target.write_bytes(data)
        result = call(wheels, workspace, filename, code, wanted)
        assert target.read_bytes() == data
        cases[name] = {**result, "fixture_sha256": sha256(data).hexdigest()}
        return result["report"]

    common = {"croniter": "7.0.0", "timezone": "UTC", "network_interfaces": ["lo"]}
    positive = (
        ("daily_leap_day_and_month_boundary", BASE, "0 0 * * *"),
        (*expectation("equal_start_excluded", "2025-02-18T16:35:00Z", 35, 16, None,
                      ["2025-02-19T16:35:00Z", "2025-02-20T16:35:00Z"]), "35 16 * * *"),
        (*expectation("weekly_sunday_crosses_year", "2025-12-29T00:00:00Z", 0, 0, {"weekday": 0},
                      ["2026-01-04T00:00:00Z", "2026-01-11T00:00:00Z"]), "0 0 * * 0"),
        (*expectation("monthly_skips_missing_31sts", "2024-01-31T06:30:00Z", 30, 6, {"month_day": 31},
                      ["2024-03-31T06:30:00Z", "2024-05-31T06:30:00Z",
                       "2024-07-31T06:30:00Z", "2024-08-31T06:30:00Z"]), "30 6 31 * *"),
        (*expectation("monthly_nonleap_february_skipped", "2025-01-29T12:01:00Z", 0, 12, {"month_day": 29},
                      ["2025-03-29T12:00:00Z", "2025-04-29T12:00:00Z"]), "0 12 29 * *"),
        (*expectation("last_start_year_wrap", "2028-12-31T23:59:59Z", 59, 23, None,
                      ["2029-01-01T23:59:00Z"]), "59 23 * * *"),
        ("deterministic_repeat", BASE, "0 0 * * *"),
    )

    for name, document, expression in positive:
        start = document["start"]
        pattern = document["pattern"]
        expected = document["expected_next"]
        assert utc_oracle(start, pattern["minute"], pattern["hour"], pattern["day"], len(expected)) == expected
        fixture(name, document, 0, {
            **common, "status": "matched", "expression": expression, "next": expected, "different_occurrences": [],
        })
    assert cases["daily_leap_day_and_month_boundary"] == cases["deterministic_repeat"]

    for idx, (anchor, minute, hour, day) in enumerate((
        ("2024-02-27T19:59:59Z", 0, 20, {"month_day": 29}),
        ("2024-02-29T20:00:01Z", 0, 20, {"month_day": 29}),
        ("2026-02-02T01:00:00Z", 0, 1, {"weekday": 1}),
        ("2027-12-31T14:49:00Z", 5, 6, {"weekday": 6}),
        ("2028-11-30T09:29:59Z", 30, 9, {"month_day": 30}),
        ("2026-05-30T00:09:59Z", 10, 0, None),
    ), start=1):
        expected = utc_oracle(anchor, minute, hour, day, 4)
        name, document = expectation(f"independent_oracle_{idx}", anchor, minute, hour, day, expected)
        fixture(name, document, 0, {**common, "status": "matched", "next": expected, "different_occurrences": []})

    for name, wrong, differing in (
        ("start_included_mismatch", ["2024-02-28T23:59:30Z", BASE["expected_next"][1]], [1]),
        ("timezone_independent_wrong_hours", ["2024-02-29T01:00:00Z", "2024-03-01T01:00:00Z"], [1, 2]),
    ):
        fixture(name, {**BASE, "expected_next": wrong}, 1, {
            **common, "status": "recurrence-mismatch", "next": BASE["expected_next"], "different_occurrences": differing,
        })

    pattern = BASE["pattern"]
    denied = {
        "unmarked_fixture": {key: val for key, val in BASE.items() if key != "synthetic_fixture"},
        "start_timezone_offset": {**BASE, "start": "2024-02-28T20:59:30-03:00"},
        "expected_timezone_offset": {**BASE, "expected_next": ["2024-02-29T00:00:00+00:00"]},
        "not_a_leap_year": {**BASE, "start": "2025-02-29T00:00:00Z"},
        "start_outside_years": {**BASE, "start": "2029-01-01T00:00:00Z"},
        "minute_range": {**BASE, "pattern": {**pattern, "minute": 60}},
        "hour_range": {**BASE, "pattern": {**pattern, "hour": 24}},
        "boolean_hour": {**BASE, "pattern": {**pattern, "hour": True}},
        "weekday_range": {**BASE, "pattern": {**pattern, "day": {"weekday": 7}}},
        "monthly_day_range": {**BASE, "pattern": {**pattern, "day": {"month_day": 32}}},
        "map_with_both_day_selectors": {**BASE, "pattern": {**pattern, "day": {"weekday": 0, "month_day": 1}}},
        "caller_supplied_expression": {**BASE, "pattern": "*/5 * * * *"},
        "caller_supplied_job_command": {**BASE, "command": "date"},
        "too_many_expected": {**BASE, "expected_next": BASE["expected_next"] * 3},
        "no_expected": {**BASE, "expected_next": []},
        "duplicate_json": b'{"start":"first","start":"second"}',
        "oversized_fixture": b" " * 2049,
    }
    for name, document in denied.items():
        fixture(name, document, 2, {"status": "refused"})

    local = workspace / "daily_leap_day_and_month_boundary.json"
    outside = workspace.parent / "outside.json"
    outside.write_bytes(local.read_bytes())
    (workspace / "linked.json").symlink_to(outside)
    (workspace / "hardlinked.json").hardlink_to(outside)
    os.mkfifo(workspace / "fifo.json")
    for label, name in (
        ("parent_scope_denied", "../outside.json"), ("absolute_scope_denied", str(outside)),
        ("symlink_denied", "linked.json"), ("hardlink_denied", "hardlinked.json"), ("fifo_denied", "fifo.json"),
    ):
        cases[label] = call(wheels, workspace, name, 2, {"status": "refused"})

    changed = workspace.parent / "changed"
    shutil.copytree(wheels, changed)
    wheel = changed / WHEEL
    raw = wheel.read_bytes()
    wheel.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    cases["wheel_tampering_refused"] = call(changed, workspace, local.name, 2, {
        "status": "refused", "reason": f"Expected exact reviewed wheel {WHEEL}",
    })
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", type=Path, required=True)
    wheels = parser.parse_args().wheels.resolve(strict=True)
    with TemporaryDirectory(prefix="f1-croniter-probe-") as temporary:
        workspace = Path(temporary, "approved")
        workspace.mkdir()
        cases = probe(wheels, workspace)
    print(json.dumps({"status": "passed", "cases": cases}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
