---
name: jsonpatch-atomic-contract-review
description: Verify the exact outcome of a bounded synthetic RFC 6902 patch and confirm that rejected operations roll back earlier in-memory changes.
license: MIT
---

1. Use one synthetic JSON fixture within the authorized workspace. Include `document`, `patch`, and `expected`. Supply `outcome` and `document` under `expected`.
2. Verify the hashes in `tools/jsonpatch-atomic-contract/requirements.lock`. With the reviewed package versions in an isolated, network-disabled Python environment, run `python -I -B tools/jsonpatch-atomic-contract/check.py WORKSPACE FIXTURE.json`.
3. Read the observed outcome, rollback flag, and canonical JSON digests. Exit 0 matches the contract. Exit 1 reports a mismatch. Exit 2 indicates rejected input or an unavailable reviewed runtime.
4. Keep assertions on this fixture's supported operations and in-memory rollback. Application-level transactions and the effects of serving a patch require separate evidence.
