# Croniter synthetic UTC recurrence

Compute up to four next occurrences of one generated five-field cron pattern. Use an approved UTF-8 JSON fixture with a UTC start timestamp, an integer minute and hour, and one optional day selector. The report shows the generated expression, UTC results and any differing occurrence positions.

```json
{
  "synthetic_fixture": "f1-croniter-utc-v1",
  "start": "2024-02-28T23:59:30Z",
  "pattern": {"minute": 0, "hour": 0, "day": null},
  "expected_next": ["2024-02-29T00:00:00Z", "2024-03-01T00:00:00Z"]
}
```

Allowed minutes are 0–59 and hours are 0–23. Use `null` for a daily occurrence, `{"weekday":0}` through `{"weekday":6}` for one weekday with Sunday 0, or `{"month_day":1}` through `{"month_day":31}` for a day of the month. A nonexistent month day is skipped. Starts may fall in 2024–2028 and expected timestamps may extend into 2029. All timestamps use `YYYY-MM-DDTHH:MM:SSZ`. The first occurrence comes strictly after the start.

Use the documented numbers and one selector. The fixture shape contains no job definitions or arbitrary cron text. The checker computes times without scheduling tasks or reading live calendars or configuration.

```sh
/usr/bin/python3.13 -I -S -B tools/croniter-utc-recurrence/check.py \
  --workspace /approved/fixtures --wheels /approved/wheels recurrence.json
/usr/bin/python3.13 -I -S -B scripts/probe_croniter_utc_recurrence.py --wheels /approved/wheels
```

The launcher fingerprints the exact three official wheels in `requirements.lock` and the reviewed Debian CPython executable. It reads one authorized fixture into a read-only sandbox with isolated namespaces and bounded resources. Exit 0 confirms all dates match, exit 1 shows a recurrence mismatch and exit 2 refuses an invalid fixture or an unavailable runtime.

Retain the upstream license notices in the wheel cache. Croniter uses MIT, python-dateutil uses BSD-3-Clause, and tzdata embeds its Apache-2.0 notice alongside the zone-data notice. [Croniter 7.0.0](https://pypi.org/project/croniter/7.0.0/) · [Pinned Croniter source and license](https://github.com/pallets-eco/croniter/blob/2884eac493da5acec6d265e915c7b8cc933a9ef5/LICENSE)
