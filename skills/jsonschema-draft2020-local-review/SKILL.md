---
name: jsonschema-draft2020-local-review
description: Check a bounded synthetic Draft 2020-12 contract using Python jsonschema and a fixed local schema.
---

# Local JSON Schema 2020-12 contract review

Use this skill for a `jsonschema` Draft 2020-12 contract. If a request specifies a different draft, ask which version the workflow should use. Example requests include “Audit jsonschema Draft 2020-12 contract in this repository” and “افحص عقد jsonschema لمسودة 2020-12 في هذا المستودع”.

## Inputs and execution

Use an explicitly selected synthetic fixture in the approved local directory. The small JSON object must contain `synthetic_fixture` with value `f1-jsonschema-draft2020-v1`, an object `instance` and a Boolean `expected_valid`. The validator uses its embedded asset contract. Use the repository's Draft-07 AJV workflow when specifically requested.

Run the pinned launcher `tools/jsonschema-draft2020-contract/check.py` with `--wheels`, `--workspace` and the relative `--contract`. Consult the launcher README for the reviewed Linux runtime and exact wheel closure. Run `scripts/probe_jsonschema_draft2020_contract.py` for synthetic acceptance.

Decline arbitrary schemas and remote references. Keep customer data, production files, credentials and network access outside this check. Keep file selections and all mutations in the operator-authorized scope.

## Evidence and output

Report the actual validity, validator keyword names and process exit. Exit `0` means the expectation matched, including intentionally invalid cases. Exit `1` means the expectation differed from the result. Exit `2` means the launcher refused the request or could not provide an isolated result. Record the pinned revision and the command exit alongside the report.
