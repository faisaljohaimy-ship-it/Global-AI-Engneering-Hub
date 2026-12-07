"""Evaluate only the staged schedule and reviewed TZif members inside the sandbox."""

from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile


DATEUTIL_WHEEL = "/input/python_dateutil-4.0.0-py3-none-any.whl"
TZDATA_WHEEL = "/input/tzdata-2026.6-py2.py3-none-any.whl"
ZONES = {"America/New_York", "Asia/Riyadh", "Australia/Lord_Howe", "Europe/Berlin"}
LOCAL = re.compile(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}")
UTC_TEXT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
COUNTS = {"gap": 0, "unique": 1, "fold": 2}


def distinct_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate schedule field")
    return result


def parse_fixture():
    data = json.loads(Path("/input/schedule.json").read_text(encoding="utf-8"), object_pairs_hook=distinct_keys)
    if not isinstance(data, dict) or set(data) != {"zone", "cases"}:
        raise ValueError("expected one zone and a list of cases")
    zone, cases = data["zone"], data["cases"]
    if not isinstance(zone, str) or zone not in ZONES or not isinstance(cases, list) or not 1 <= len(cases) <= 16:
        raise ValueError("expected a reviewed zone and 1 to 16 cases")

    seen = set()
    for case in cases:
        if not isinstance(case, dict) or set(case) != {"local", "kind", "utc"}:
            raise ValueError("expected local, kind and utc")
        local, kind, instants = case["local"], case["kind"], case["utc"]
        if not isinstance(local, str) or not LOCAL.fullmatch(local) or local in seen:
            raise ValueError("use unique minute-precision local times from 2000 to 2099")
        datetime.fromisoformat(local)
        seen.add(local)
        if not isinstance(kind, str) or kind not in COUNTS or not isinstance(instants, list):
            raise ValueError("use gap, unique, or fold with an array of UTC instants")
        if len(instants) != COUNTS[kind] or not all(isinstance(t, str) and UTC_TEXT.fullmatch(t) for t in instants):
            raise ValueError("UTC instants must match the expected classification count")
        if sorted(set(instants)) != instants:
            raise ValueError("UTC instants must be sorted and distinct")
        for instant in instants:
            datetime.fromisoformat(instant)
    return zone, cases


def evaluate(zone, cases):
    sys.path[:0] = [DATEUTIL_WHEEL, TZDATA_WHEEL]
    import dateutil
    import tzdata
    from dateutil.tz import datetime_ambiguous, datetime_exists, tzfile

    if (dateutil.__version__, tzdata.__version__, tzdata.IANA_VERSION) != ("4.0.0", "2026.6", "2026f"):
        raise RuntimeError("unexpected package version in the pinned worker")
    with ZipFile(TZDATA_WHEEL) as wheel:
        data = wheel.read(f"tzdata/zoneinfo/{zone}")
    tz = tzfile(BytesIO(data), filename=zone)

    observations = []
    for case in cases:
        wall = datetime.fromisoformat(case["local"])
        if not datetime_exists(wall, tz):
            kind, instants = "gap", []
        else:
            kind = "fold" if datetime_ambiguous(wall, tz) else "unique"
            instants = sorted(
                wall.replace(tzinfo=tz, fold=fold).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
                for fold in range(COUNTS[kind])
            )
        observations.append({"local": case["local"], "kind": kind, "utc": instants,
                             "matched": (kind, instants) == (case["kind"], case["utc"])})
    matched = all(item["matched"] for item in observations)
    report = {"version": dateutil.__version__, "iana": tzdata.IANA_VERSION, "zone": zone,
              "tzif_sha256": sha256(data).hexdigest(), "matched": matched, "observations": observations}
    print(json.dumps(report, sort_keys=True))
    return 0 if matched else 1


if __name__ == "__main__":
    try:
        zone, cases = parse_fixture()
    except (ValueError, RecursionError):
        raise SystemExit(2) from None
    raise SystemExit(evaluate(zone, cases))
