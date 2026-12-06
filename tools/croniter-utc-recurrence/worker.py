"""Compute the next UTC timestamps of one generated five-field cron pattern."""

from datetime import datetime, timedelta, timezone
from importlib.metadata import version
import json
import re
import socket
import sys


PINS = {"croniter": "7.0.0", "python-dateutil": "4.0.0", "tzdata": "2026.6"}
UTC_VALUE = re.compile(r"202[4-9]-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def distinct_pairs(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Duplicate synthetic fixture member")
    return result


def utc(value):
    if not isinstance(value, str) or UTC_VALUE.fullmatch(value) is None:
        raise ValueError("Expected a bounded UTC timestamp with a literal Z suffix")
    return datetime.fromisoformat(value)


def bounded_int(value, lower, upper):
    return type(value) is int and lower <= value <= upper


def cron_fields(pattern):
    if not isinstance(pattern, dict) or set(pattern) != {"minute", "hour", "day"}:
        raise ValueError("Expected fixed numerical cron fields")
    minute, hour, day = (pattern[field] for field in ("minute", "hour", "day"))
    if not bounded_int(minute, 0, 59) or not bounded_int(hour, 0, 23):
        raise ValueError("Invalid synthetic hour or minute")
    if day is None:
        monthday, weekday = "*", "*"
    elif isinstance(day, dict) and set(day) == {"weekday"} and bounded_int(day["weekday"], 0, 6):
        monthday, weekday = "*", day["weekday"]
    elif isinstance(day, dict) and set(day) == {"month_day"} and bounded_int(day["month_day"], 1, 31):
        monthday, weekday = day["month_day"], "*"
    else:
        raise ValueError("Expected a single bounded day-of-week or day-of-month selector")
    return f"{minute} {hour} {monthday} * {weekday}"


def fixture_from(data):
    fixture = json.loads(data.decode("utf-8"), object_pairs_hook=distinct_pairs)
    if (not isinstance(fixture, dict) or set(fixture) != {"synthetic_fixture", "start", "pattern", "expected_next"}
            or fixture["synthetic_fixture"] != "f1-croniter-utc-v1"
            or not isinstance(fixture["expected_next"], list) or not 1 <= len(fixture["expected_next"]) <= 4):
        raise ValueError("Expected a marked bounded UTC fixture")
    start = utc(fixture["start"])
    if start.year > 2028:
        raise ValueError("Fixture start must fall in 2024 through 2028")
    return start, cron_fields(fixture["pattern"]), [utc(value) for value in fixture["expected_next"]]


def replay(start, expression, expected):
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("Expected an isolated loopback-only network namespace")
    sys.path[:0] = sys.argv[1:]
    from croniter import croniter

    if any(version(name) != pin for name, pin in PINS.items()):
        raise RuntimeError("Unexpected Croniter or dependency version")

    schedule = croniter(expression, start, ret_type=datetime, max_years_between_matches=1)
    actual = [schedule.get_next(datetime) for _ in expected]
    previous = [start, *actual[:-1]]
    if any(value.tzinfo != timezone.utc or value.second != 0 or value.microsecond != 0 or value <= before
           or value - start > timedelta(days=370) for before, value in zip(previous, actual, strict=True)):
        raise RuntimeError("Croniter result is outside the bounded UTC recurrence profile")
    differing = [number for number, (want, got) in enumerate(zip(expected, actual, strict=True), start=1) if want != got]
    return (1 if differing else 0), {
        "status": "recurrence-mismatch" if differing else "matched",
        "croniter": PINS["croniter"],
        "network_interfaces": ["lo"],
        "timezone": "UTC",
        "expression": expression,
        "next": [value.isoformat(timespec="seconds").replace("+00:00", "Z") for value in actual],
        "different_occurrences": differing,
    }


def main():
    try:
        start, expression, expected = fixture_from(sys.stdin.buffer.read(2049))
        code, report = replay(start, expression, expected)
    except (ValueError, RecursionError):
        code, report = 2, {"status": "refused", "reason": "Invalid or out-of-scope synthetic UTC recurrence fixture"}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
