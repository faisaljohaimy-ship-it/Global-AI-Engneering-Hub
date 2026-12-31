---
name: text-diff-budget-review
description: Audit the total added and removed lines between two approved local UTF-8 snapshots using GNU diff.
license: MIT
---

1. Confirm the two scoped relative file paths, the approved workspace and the maximum total changed lines. Each UTF-8 file must be at most 64 KiB and 2,048 lines.
2. Use the [reviewed GNU diff runtime](../../tools/gnu-diff-budget/README.md) to compare those snapshots:

   ```sh
   python3 -I -B tools/gnu-diff-budget/check.py --workspace "$AUTHORIZED_TEXT" \
     --runtime "$F1_DIFF_RUNTIME" --max-changed 20 before.txt after.txt
   ```

3. Report the added and removed line counts. Exit 0 meets the budget, exit 1 exceeds it, and exit 2 indicates an invalid input or unavailable runtime. A replacement contributes one removed and one added line. The report contains counts only.
