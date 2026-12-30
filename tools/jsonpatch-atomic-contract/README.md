# Atomic JSON Patch fixture

This checker verifies the exact result of one synthetic RFC 6902 patch with the reviewed `jsonpatch` 1.48 and `jsonpointer` 3.12 pure-Python wheels. The pins are in `requirements.lock`. Both upstream packages use BSD-3-Clause. [jsonpatch license](https://github.com/stefankoegl/python-json-patch/blob/ff82daa266cbf322d257a93e367d3d261f331b60/LICENSE) · [jsonpointer license](https://github.com/stefankoegl/python-json-pointer/blob/54039218ed8d18e5125742cd0d87e429910333d3/LICENSE.txt)

```json
{
  "document": {"enabled": false, "status": "draft"},
  "patch": [
    {"op": "replace", "path": "/status", "value": "ready"},
    {"op": "test", "path": "/enabled", "value": true}
  ],
  "expected": {"outcome": "test-failed", "document": {"enabled": false, "status": "draft"}}
}
```

The checker requests native `in_place=True, atomic=True` application. A rejected test or conflict must leave the input object unchanged in memory before an expected failure can pass. The report gives digests of the input and actual result. Comparison uses canonical JSON with sorted keys, preserving JSON representations such as `true`, `1`, and `1.0`.

Use an object or array root, 1 to 24 non-root operations, and at most one `copy`. The JSON input is limited to 16 KiB with a maximum nesting depth of 24. The fixture must be a single regular file in the authorized workspace. Duplicate JSON keys, symbolic links, hard links, and out-of-workspace filenames are rejected.

After installing the reviewed wheels in an isolated virtual environment from an offline wheel directory with `--require-hashes`, run the checker or the repeatable probe in the network-disabled sandbox. Use the Python executable from that environment.

```sh
"$REVIEWED_PYTHON" -I -B tools/jsonpatch-atomic-contract/check.py WORKSPACE FIXTURE.json
"$REVIEWED_PYTHON" -I -B scripts/probe_jsonpatch_atomic_contract.py
```
