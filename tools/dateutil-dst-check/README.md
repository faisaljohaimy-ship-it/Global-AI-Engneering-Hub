# Dateutil local-time schedule check

This checker compares expected scheduling decisions against `datetime_exists`, `datetime_ambiguous`, and dateutil `tzfile` UTC conversions. It reads a single small synthetic JSON file under the authorized workspace. The worker sees a read-only staged copy, the two pinned wheels and Debian CPython under Bubblewrap with network isolation. The TZif data is read directly from an allowlisted member of the pinned wheel.

| Official wheel | SHA-256 |
| --- | --- |
| `python_dateutil-4.0.0-py3-none-any.whl` | `a5e246f79eb80475e691bf93862cead98decd8a498cf53ba0516fcdc0f50dc1c` |
| `tzdata-2026.6-py2.py3-none-any.whl` | `0a10eec6e13ef16b627fabed9a5f2ba61a62b1c67f327305f4e7e412a70b4aec` |

Prepare both wheels from the published [python-dateutil 4.0.0](https://pypi.org/project/python-dateutil/4.0.0/) and [tzdata 2026.6](https://pypi.org/project/tzdata/2026.6/) releases. The wrapper checks the wheel digests and the reviewed x86_64 Debian `/usr/bin/python3.13` interpreter and linked-library bytes before execution. The `tzdata` wheel is the full mandatory package dependency closure of `python-dateutil` on this runtime. The dateutil wheel records BSD-3-Clause metadata and ships BSD-3-Clause and Apache-2.0 notices. The tzdata packaging uses Apache-2.0 and the IANA zone data is in the public domain.

```json
{
  "zone": "America/New_York",
  "cases": [
    {"local": "2026-03-08T02:30", "kind": "gap", "utc": []},
    {"local": "2026-11-01T01:30", "kind": "fold", "utc": ["2026-11-01T05:30:00Z", "2026-11-01T06:30:00Z"]}
  ]
}
```

Run the checker for this fixture or replay the acceptance probe with the same private wheelhouse.

```bash
python3 -I -S -B tools/dateutil-dst-check/check.py --workspace /authorized/fixtures --runtime /reviewed/wheels schedule.json
python3 -I -S -B scripts/probe_dateutil_dst_check.py /reviewed/wheels
```
