---
name: markdown-structure-review
description: Inventory headings and link targets in one local CommonMark document and review abrupt outline-level jumps.
license: MIT
---

1. Confirm the one Markdown document under 64 KiB is synthetic, public or redacted. Decide whether heading level jumps should fail the current check.
2. Verify the private markdown-it-py and mdurl wheel pins. In a read-only, no-network sandbox with a ten-second limit, run its Python with -I -B on tools/markdown-structure/check.py WORKSPACE FILE. Add --reject-skipped-levels only when required.
3. Review top-level heading tokens, link targets and heading jumps. The link line is the beginning of its containing Markdown block. The tokenizer disables HTML and does not render or fetch links. Exit 0 completes inventory, exit 1 detects a heading-level jump under the explicit flag, and exit 2 means unusable input.
4. Report the affected lines and scope. Treat link targets as text for review.
