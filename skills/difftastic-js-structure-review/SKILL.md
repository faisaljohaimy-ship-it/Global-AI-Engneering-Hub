---
name: difftastic-js-structure-review
description: Compare two bounded authorized JavaScript fixtures using the pinned Difftastic structural diff offline.
license: MIT
---

1. Select one approved synthetic directory containing `before.js` and `after.js`, both UTF-8 and at most 4 KiB. Obtain the [reviewed Difftastic binary](../../tools/difftastic-js-structure-check/README.md).
2. Run the offline comparison.

   ```sh
   python3 -I -S -B tools/difftastic-js-structure-check/check.py --difft "$F1_DIFFT" --workspace "$AUTHORIZED_FIXTURES"
   ```

3. Report byte equality, `no-syntax-difference-reported`, Difftastic's observed structural changes and line numbers, or refusal. Exit 0 reports equality or no delta from Difftastic, exit 1 reports Difftastic's structural delta, and exit 2 means the input or runtime was refused. The source remains unchanged.
4. Scope the result to Difftastic's report. A break immediately after `return` can affect runtime behavior and still produce zero reported syntax differences. Use a separate check for complete JavaScript syntax validation or runtime behavior.
