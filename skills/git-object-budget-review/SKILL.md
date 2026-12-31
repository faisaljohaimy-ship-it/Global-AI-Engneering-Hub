---
name: git-object-budget-review
description: Compare the largest reachable Git blob in an authorized self-contained checkout with a byte budget.
license: MIT
---

Select one authorized local checkout and the documented byte limit. From a reviewed Hub checkout run `python3 tools/git-sizer-object-budget/check.py --repository "$AUTHORIZED_CHECKOUT" --git-sizer "$F1_GIT_SIZER" --max-blob-bytes 10000000`. Use the pinned publisher build specified in `tools/git-sizer-object-budget/README.md`. Report the largest blob size and threshold. Exit `1` flags an exceeded budget and exit `2` indicates an unsupported checkout, input, or runtime error.
