---
name: rich-table-width-review
description: Check a bounded plain-text Rich table for clipped cells under a fixed width, using approved synthetic label/value pairs.
---

Use the reviewed `tools/rich-table-width-contract/check.py` checker for an
explicit Rich table width audit. Report the requested width, observed width,
row count and preserved row count. The renderer works in memory and treats
all bracketed text as literal cell data.
