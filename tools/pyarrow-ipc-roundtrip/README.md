# Synthetic Arrow IPC round trip

The checker creates an uncompressed Arrow IPC stream in memory, decodes one
batch and verifies its schema, dictionary order, and nullable values using
PyArrow 26.0.1. Its report gives types, counts and an IPC digest.

```json
{
  "labels": ["قمر", null, "قمر", "شمس"],
  "values": [10, null, -1, 3],
  "expected": {
    "labels": ["قمر", null, "قمر", "شمس"],
    "values": [10, null, -1, 3],
    "dictionary": ["قمر", "شمس"]
  }
}
```

The input contains 1 to 32 synthetic rows. Labels are null or printable strings
of up to 64 UTF-8 bytes. Measurements are null or signed int64 integers. The
dictionary indices are int8. Provide a regular JSON fixture of at most 16 KiB
inside the authorized workspace. The checker creates its own IPC bytes from
that fixture.

Use the pin in `requirements.lock` to install the exact Linux x86_64 CPython
3.12 wheel from an approved offline wheel directory with `--require-hashes`.
Run the reviewed Python with read-only source mounts and the network disabled.

```sh
"$REVIEWED_PYTHON" -I -B tools/pyarrow-ipc-roundtrip/check.py WORKSPACE FIXTURE.json
"$REVIEWED_PYTHON" -I -B scripts/probe_pyarrow_ipc_roundtrip.py
```

Exit 0 confirms the expected typed replay, exit 1 reports a mismatch and exit 2
refuses the fixture or runtime. The qualification covers the local synthetic IPC
path. [Publisher source](https://github.com/apache/arrow/tree/9e5d6978e9acf372cc989aaaf94e863fe8582c90) · [PyPI wheel](https://pypi.org/project/pyarrow/26.0.1/)
