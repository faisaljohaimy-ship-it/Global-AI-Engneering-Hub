---
name: rego-decision-table-review
description: Check the expected allow and deny decisions of a synthetic roles-by-action table with pinned OPA and a fixed Rego policy. Use for an explicit OPA or Rego decision-table audit.
license: MIT
---

1. Prepare one approved synthetic JSON fixture with `allowed_roles` and `cases`. Each action maps to a list of role slugs. For each case include `label`, `role`, `action`, and Boolean `allow`. Include an expected allow, a deny for an unlisted role, and a deny for an unlisted action. Keep case labels and role/action pairs unique.
2. Run from the reviewed Hub checkout in a read-only, no-network sandbox with a private temporary directory. Provide the reviewed Linux x86-64 OPA 1.23.0 binary. The wrapper accepts JSON data and applies the fixed authorization decision in `tools/opa-decision-table/policy.rego`.

   ```sh
   python3 -I -B tools/opa-decision-table/check.py \
     --opa "$F1_OPA_BINARY" --workspace "$AUTHORIZED_SYNTHETIC_FIXTURES" decisions.json
   ```

3. Report the number of evaluated cases, failing labels and runtime version. Exit 0 means every decision matched, 1 means at least one expectation failed, and 2 means the audit did not complete. The evidence covers the review fixture and its fixed role/action rule. Use a separate authorization scope for deployment and live policies.
