---
name: spdx-license-policy-review
description: Check standalone SPDX expressions against an explicit local allowlist, preserving AND, OR and WITH semantics.
license: MIT
---

1. Confirm the allowlist comes from the authorized task owner. In one local JSON file, use allow for exact approved license or license WITH exception atoms and expressions for the SPDX expressions to check.
2. Verify the private license-expression and boolean.py runtime pins. In a read-only, no-network sandbox with a ten-second limit, run its Python with -I -B on tools/spdx-license-policy/check.py WORKSPACE POLICY_JSON.
3. Report each policy result. AND requires all atoms, OR needs one viable alternative and WITH needs the exact paired allowlist entry. Exit 0 satisfies the given allowlist, exit 1 finds a policy mismatch, and exit 2 reports malformed, unsupported or out-of-scope input.
4. Keep the result scoped to the given policy and recognized SPDX identifiers. File attribution, license ownership and redistribution rights require their own evidence.
