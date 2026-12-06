---
name: xlsxwriter-workbook-format-review
description: Verify style, typed cells and the literal SUM formula of one generated synthetic XlsxWriter workbook.
---

1. Confirm the request concerns an approved synthetic Excel workbook formatting fixture. Use only the fixed layout in `tools/xlsxwriter-synthetic-workbook/README.md`.
2. Prepare a UTF-8 JSON fixture with the documented marker, an approved display format, one to six integer values and the expected XML-derived verdict. Keep formula generation inside the checker.
3. Run the documented checker in the reviewed local no-network runtime. Report the workbook digest, whether the format, stored amounts and literal formula matched, and any refusal. Use the probe script for repeatable acceptance evidence.
