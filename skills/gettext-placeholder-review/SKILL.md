---
name: gettext-placeholder-review
description: Check a local Arabic or English gettext catalog for lost named placeholders and missing plural forms.
license: MIT
---

1. Confirm the one local UTF-8 PO catalog is synthetic, public or redacted, and identify the intended locale. Use the check for named Python printf placeholders such as %(count)d, with the same names and conversion letters in source and translation.
2. Verify the private Babel runtime's wheel pin. In a read-only, no-network sandbox with a ten-second limit, run its Python with -I -B on tools/gettext-placeholder-check/check.py WORKSPACE FILE --locale ar. Use en for English.
3. Report issue line, rule and plural variant when available. Exit 0 satisfies the supported contract, exit 1 identifies a missing form or a placeholder mismatch, and exit 2 means unusable inputs or unsupported formatting. Review the rule and the required locale before making changes.
4. The check parses live message entries and emits no translation text. It neither renders a translated interface nor judges translation quality.
