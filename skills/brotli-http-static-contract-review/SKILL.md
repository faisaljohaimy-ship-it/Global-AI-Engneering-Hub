---
name: brotli-http-static-contract-review
description: Check HTTP Brotli and identity negotiation, representation headers, and a fixed static asset byte budget without network access.
license: MIT
---

1. Use one approved synthetic JSON fixture with `accept_encoding`, `expected` status and encoding, and a `body_budget` in bytes. The three expected pairs are `200` with `br`, `200` with `identity`, and `406` with JSON `null`.
2. Run `$REVIEWED_PYTHON -I -B tools/brotli-http-static-contract/check.py WORKSPACE FIXTURE_JSON` in a read-only, network-disabled sandbox using the reviewed runtime. The checker uses its built-in CSS payload.
3. Report the HTTP status, `Vary`, response encoding when present, content length, digest comparison, and byte budget. Exit 0 confirms the contract, exit 1 reports a mismatch, and exit 2 refuses unsupported input or runtime.
