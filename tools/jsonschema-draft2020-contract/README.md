# jsonschema Draft 2020-12 fixture

This read-only launcher checks one operator-approved synthetic JSON asset fixture with python-jsonschema 4.26.0. The embedded schema exercises a local `$defs` reference, `dependentRequired` and conditional `unevaluatedProperties`. A disabled external resource registry and a fresh, verified loopback-only Bubblewrap network namespace keep retrieval offline. The worker receives the selected bytes on stdin, exact wheel bytes and the local runtime. Fixture paths, host credentials, user plugin locations, production and customer data stay outside its inputs.

Use reviewed Debian CPython 3.13.5 at `/usr/bin/python3.13` on Linux x86-64 with the standard system libraries and Bubblewrap at `/usr/bin/bwrap` supporting fresh namespaces. Provide the five exact official PyPI wheels listed in `check.py` in a local directory. The launcher verifies all wheel SHA-256 digests and the interpreter SHA-256 before it runs. It loads only the selected wheel closures. Failure to start an isolated worker is a refusal.

A valid example fixture is:

```json
{
  "synthetic_fixture": "f1-jsonschema-draft2020-v1",
  "instance": {"asset": {"id": "item-001"}, "mode": "local"},
  "expected_valid": true
}
```

Run the read-only check and the acceptance suite:

```bash
/usr/bin/python3.13 -I -B tools/jsonschema-draft2020-contract/check.py \
  --wheels /approved/wheels --workspace /approved/fixtures --contract asset.json
/usr/bin/python3.13 -I -B scripts/probe_jsonschema_draft2020_contract.py \
  --wheels /approved/wheels
```

Exit 0 means the expected validity matched, exit 1 means mismatch and exit 2 means refusal. Successful validator reports name the draft, tested package version and validation keywords without echoing the fixture.

The reviewed official releases are jsonschema 4.26.0, jsonschema-specifications 2025.9.1, referencing 0.37.0, attrs 26.1.0, and rpds-py 2026.9.1. Each wheel and source archive retains its publisher's MIT license. The platform-specific rpds-py native wheel includes a CycloneDX SBOM with Rust package license information. Keep the upstream wheel licenses and SBOM when reusing these artifacts. The launcher ships no third-party source or wheel.
