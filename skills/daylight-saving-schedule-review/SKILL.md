---
name: daylight-saving-schedule-review
description: Verify dateutil daylight-saving gap, fold and UTC expectations for scoped synthetic schedules offline.
---

Use this when the authorized task asks to verify how a wall-clock schedule behaves at a timezone transition. The checker uses IANA `2026f` for America/New_York, Asia/Riyadh, Australia/Lord_Howe and Europe/Berlin.

1. Prepare a JSON fixture directly within the authorized workspace. Set `zone` to one of the reviewed timezone keys. For each row in `cases`, give `local` as `YYYY-MM-DDTHH:MM` without offset, `kind` as `gap`, `unique` or `fold`, and `utc` as an ordered list of zero, one or two expected `YYYY-MM-DDTHH:MM:SSZ` values. Use up to 16 unique local times from 2000 to 2099.
2. Put the two hash-verified wheels in a private runtime directory. See the [pinned runtime](../../tools/dateutil-dst-check/README.md).
3. Run `python3 -I -S -B tools/dateutil-dst-check/check.py --workspace "$authorized_workspace" --runtime "$verified_wheels" schedule.json`. Use `0` as a match, `1` as a mismatch with the observed values, and `2` as a refused input or unavailable runtime. A fold has two possible instants and a gap has none.
