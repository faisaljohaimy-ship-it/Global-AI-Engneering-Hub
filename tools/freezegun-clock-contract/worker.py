"""Run a deterministic clock case only inside the dedicated worker process."""

import datetime
import json
from pathlib import Path
import re
import sys
import time


UTC_TEXT = re.compile(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
NANOS_PER_SECOND = 1_000_000_000
REFERENCES = ("time_ns", "monotonic_ns", "perf_counter_ns")


class SyntheticExit(Exception):
    """Leave the fixture context through its expected exception path."""


def distinct_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("repeated fixture key")
    return result


def parse_fixture():
    values = json.loads(Path("/input/fixture.json").read_text(encoding="utf-8"), object_pairs_hook=distinct_keys)
    if not isinstance(values, dict) or set(values) != {"start_utc", "advance_seconds", "expected_utc", "exit_mode"}:
        raise ValueError("expected start, integer advance, expected final UTC and exit mode")
    for key in ("start_utc", "expected_utc"):
        if not isinstance(values[key], str) or not UTC_TEXT.fullmatch(values[key]):
            raise ValueError("use second-precision UTC labels in 2000–2099")
        datetime.datetime.fromisoformat(values[key])
    seconds = values["advance_seconds"]
    start = datetime.datetime.fromisoformat(values["start_utc"])
    if type(seconds) is not int or not 0 <= seconds <= 86400:
        raise ValueError("use an integer manual advance from 0 to 86400 seconds")
    if (start + datetime.timedelta(seconds=seconds)).year > 2099:
        raise ValueError("keep the final instant within the reviewed year range")
    if values["exit_mode"] not in ("normal", "exception"):
        raise ValueError("expected normal or exception exit mode")
    return values, start


def snapshot():
    wall = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return wall, time.time_ns(), time.monotonic_ns(), time.perf_counter_ns()


def evaluate(values, start):
    sys.path[:0] = ["/input/freezegun-1.5.5-py3-none-any.whl",
                   "/input/python_dateutil-4.0.0-py3-none-any.whl",
                   "/input/tzdata-2026.6-py2.py3-none-any.whl"]
    import dateutil
    import freezegun
    import tzdata

    if (freezegun.__version__, dateutil.__version__, tzdata.__version__) != ("1.5.5", "4.0.0", "2026.6"):
        raise RuntimeError("unexpected package version in the pinned clock worker")
    originals = (datetime.datetime, datetime.date, *(getattr(time, name) for name in REFERENCES))
    start_ns = int(start.timestamp()) * NANOS_PER_SECOND
    delta = values["advance_seconds"]
    exception_seen = False
    try:
        with freezegun.freeze_time(start, tick=False) as clock:
            initial = snapshot()
            time.sleep(0.012)
            initial_held = snapshot() == initial
            clock.tick(delta=datetime.timedelta(seconds=delta))
            final = snapshot()
            if values["exit_mode"] == "exception":
                raise SyntheticExit()
    except SyntheticExit:
        exception_seen = True
    current = (datetime.datetime, datetime.date, *(getattr(time, name) for name in REFERENCES))
    restored = all(before is after for before, after in zip(originals, current, strict=True))
    deltas = tuple(after - before for before, after in zip(initial[1:], final[1:], strict=True))
    delta_ns = delta * NANOS_PER_SECOND
    matched = (
        initial[0] == values["start_utc"] and initial[1] == start_ns and initial_held
        and final[0] == values["expected_utc"] and deltas == (delta_ns,) * 3
        and restored and exception_seen == (values["exit_mode"] == "exception")
    )
    report = {"version": freezegun.__version__, "clock_scope": "UTC",
              "initial_utc": initial[0], "initial_held": initial_held, "final_utc": final[0],
              "elapsed_ns": dict(zip(REFERENCES, deltas, strict=True)), "restored": restored,
              "exception_seen": exception_seen, "matched": matched}
    print(json.dumps(report, sort_keys=True))
    return int(not matched)


if __name__ == "__main__":
    try:
        fixture, instant = parse_fixture()
    except (ValueError, RecursionError):
        raise SystemExit(2) from None
    raise SystemExit(evaluate(fixture, instant))
