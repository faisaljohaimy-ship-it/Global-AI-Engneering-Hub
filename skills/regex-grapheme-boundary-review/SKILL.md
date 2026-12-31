---
name: regex-grapheme-boundary-review
description: Check Unicode grapheme cluster boundaries for scoped text using the reviewed fixed regex matcher.
---

Use `tools/regex-grapheme-contract/check.py` for explicit grapheme boundary
contracts. Supply the authorized text and expected Unicode code-point
endpoints via standard input. Report the count and endpoints. An exit code
of 1 identifies a segmentation disagreement.

Use only the pinned wheel and the fixed extended grapheme expression. This
check addresses text segmentation. Font rendering, visual order, terminal cell
widths, and caller-provided regular expressions are outside its scope.
