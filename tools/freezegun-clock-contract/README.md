# Offline Freezegun UTC clock contract

The worker uses the real `freeze_time` context to hold an aware UTC datetime across a short sleep, advance it explicitly, and observe `time_ns`, `monotonic_ns` and `perf_counter_ns`. After normal or deliberate exception exit, it checks that the original date and datetime classes and the three measured time functions have been restored by identity. The wrapper runs it in a fresh network namespace and gives it only one small read-only fixture, three verified wheels and the pinned Debian CPython runtime. Freezegun changes references inside the worker process.

| Official wheel | SHA-256 | License |
| --- | --- | --- |
| `freezegun-1.5.5-py3-none-any.whl` | `cd557f4a75cf074e84bc374249b9dd491eaeacd61376b9eb3c423282211619d2` | Apache-2.0 |
| `python_dateutil-4.0.0-py3-none-any.whl` | `a5e246f79eb80475e691bf93862cead98decd8a498cf53ba0516fcdc0f50dc1c` | BSD-3-Clause with packaged notices |
| `tzdata-2026.6-py2.py3-none-any.whl` | `0a10eec6e13ef16b627fabed9a5f2ba61a62b1c67f327305f4e7e412a70b4aec` | Apache-2.0 package and public-domain IANA data |

Obtain the wheels from [Freezegun 1.5.5](https://pypi.org/project/freezegun/1.5.5/), [python-dateutil 4.0.0](https://pypi.org/project/python-dateutil/4.0.0/) and [tzdata 2026.6](https://pypi.org/project/tzdata/2026.6/). The Freezegun wheel's Python files match upstream commit `c9bf52c5aa12ea1b5b8647a136a92504ea071f2f`. The checker verifies the exact wheel, CPython and native library digests before execution. The reviewed closure adds no optional packages.

```json
{
  "start_utc": "2026-12-31T23:59:55Z",
  "advance_seconds": 10,
  "expected_utc": "2027-01-01T00:00:05Z",
  "exit_mode": "normal"
}
```

```sh
python3 -I -S -B tools/freezegun-clock-contract/check.py --workspace WORKSPACE --runtime WHEELS fixture.json
python3 -I -S -B scripts/probe_freezegun_clock_contract.py WHEELS
```

Exit 0 confirms the fixture. Exit 1 records a disagreement. Exit 2 identifies refused input or unavailable execution. The evidence covers explicit UTC advancement and restoration of the observed references inside the dedicated process.
