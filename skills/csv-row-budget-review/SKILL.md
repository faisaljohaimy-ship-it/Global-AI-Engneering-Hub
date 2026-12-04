---
name: csv-row-budget-review
description: Check whether one local CSV export fits a specified row budget with the pinned Miller runtime.
license: MIT
---

Choose one authorized CSV export and obtain the documented maximum data-row count. Stage the reviewed Linux x86-64 Miller build in `tools/miller-csv-row-budget/README.md`. Run `python3 tools/miller-csv-row-budget/check.py --workspace "$AUTHORIZED_WORKSPACE" --miller "$F1_MILLER" --max-rows 1000 export.csv`. The wrapper passes bounded data to Miller in a network-isolated sandbox. Report the row count, threshold, and whether the file fits. The checker reports malformed CSV as an input error.
