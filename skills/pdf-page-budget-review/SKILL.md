---
name: pdf-page-budget-review
description: Check the actual page count of a small local PDF against an explicit budget.
license: MIT
---

1. Confirm that the one local PDF is synthetic, public or redacted. Identify the required maximum page count and authorized workspace. The checker accepts regular unencrypted PDFs up to 1 MiB.
2. Verify the private pypdf runtime's wheel pin. In a read-only, no-network sandbox with a ten-second limit, run its Python with -I -B on tools/pdf-page-budget/check.py WORKSPACE FILE --max-pages LIMIT.
3. Report the page count, limit and exit status. Exit 0 meets the budget, exit 1 exceeds it and exit 2 means the document or scope is unusable. The checker reads the page tree only. It does not extract content, attachments or scripts.
