---
name: jinja2-template-input-review
description: Review undeclared Jinja2 template context variables with a bounded offline syntax-tree inspection.
license: MIT
---

1. Prepare one authorized synthetic JSON fixture with a UTF-8 `template` string up to 4 KiB and an `expected_variables` list of the context names. Use the [reviewed Jinja2 and MarkupSafe wheels](../../tools/jinja2-template-input-check/README.md).
2. Run the read-only AST check.

   ```sh
   python3 -I -S -B tools/jinja2-template-input-check/check.py --workspace "$AUTHORIZED_FIXTURES" --runtime "$WHEELS" fixture.json
   ```

3. Report the observed context names, missing expectations, unexpected references or refusal. Exit 0 matches, exit 1 is an inventory mismatch, and exit 2 is a refusal. Findings cover the allowed template syntax and all of its branch references.
