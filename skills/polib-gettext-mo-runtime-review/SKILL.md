---
name: polib-gettext-mo-runtime-review
description: Compile a fixed synthetic GNU gettext MO catalogue with polib and verify runtime lookup semantics offline.
---

# polib GNU MO runtime review

Use this skill for explicit polib GNU MO compilation and runtime checks. Example requests include “Audit polib GNU MO compile in this repository” and “افحص تجميع polib لملف MO في هذا المستودع”.

Use the exact reviewed polib wheel and the fixed synthetic catalogue. Run `scripts/probe_polib_mo_runtime.py` for the acceptance suite or the checker described in `tools/polib-mo-runtime/README.md` for a scoped comparison against a trusted MO digest. Keep project and customer catalogues outside this fixture. Use the separate gettext placeholder skill to check placeholder preservation in a selected PO catalogue.

Report the polib revision, compiled MO digest, lookup results and process exit. Expect exit 0 when the digest and lookup semantics match, exit 1 when either differs and exit 2 for a refused or unavailable isolated run. Preserve any failed check in the report.
