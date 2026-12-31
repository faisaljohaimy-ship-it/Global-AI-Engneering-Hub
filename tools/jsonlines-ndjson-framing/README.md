# Offline NDJSON framing and count

Select one small synthetic export directly under an approved directory and supply its independently expected object count. The pinned jsonlines reader checks UTF-8 object records. LF and CRLF are physical separators. A Unicode line or paragraph separator inside a string stays part of the record. Each file ends with LF. Empty rows, UTF-8 BOMs, JSON text sequence markers, literal embedded carriage returns, duplicate object keys and nonstandard numeric constants fail the check.

The profile accepts at most 64 KiB, 100 records and 2,048 bytes per physical row including its terminator. It reports only the count or the first malformed physical line. A valid file with an unexpected count fails even if every individual row parses.

Use the official [jsonlines 4.0.0](https://pypi.org/project/jsonlines/4.0.0/) (BSD-3-Clause) and [attrs 26.1.0](https://pypi.org/project/attrs/26.1.0/) (MIT) wheels. The checker verifies both wheel SHA-256 values and its Debian CPython 3.13 runtime files. It passes just the selected fixture bytes to a Bubblewrap worker with loopback as its sole network interface. The worker uses read-only wheel and runtime mounts.

```sh
python3 -I -S -B tools/jsonlines-ndjson-framing/check.py \
  --workspace WORKSPACE --fixture sample.ndjson --wheels WHEELS --expected-rows 3
python3 -I -S -B scripts/probe_jsonlines_ndjson_framing.py --wheels WHEELS
```

Exit 0 matches all constraints. Exit 1 reports malformed framing, a malformed object row or a count disagreement. Exit 2 describes a refused file selection or unavailable pinned runtime. This profile covers physical framing and observed count; record-specific application semantics require their own checks.
