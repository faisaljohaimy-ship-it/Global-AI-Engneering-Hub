---
name: rfc3986-uri-normalization-review
description: Check one selected synthetic HTTP(S) URI normalization fixture with pinned RFC3986 in a read-only no-network worker.
---

1. Confirm the request is to audit an expected RFC 3986 URI normalization. Use fixture data the operator approved, with only the fixed hosts `fixture.example` and `fixture.invalid`. Apply this skill to URI text normalization only.
2. Create a UTF-8 JSON file with `synthetic_fixture` set to `f1-rfc3986-uri-v1`, `uri` and `expected_normalized`. Check the environment and wheel against `tools/rfc3986-synthetic-uri/README.md`.
3. Run the documented `check.py` command for the selected file in the approved local workspace. Report the normalized URI and whether it matches. For refusal, report the input or runtime limit. For a replay, run `scripts/probe_rfc3986_synthetic_uri.py` with the approved wheel directory and record the result.
