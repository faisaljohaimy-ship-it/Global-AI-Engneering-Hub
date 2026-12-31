---
name: hadolint-dockerfile-policy-review
description: Review one bounded authorized Dockerfile with the offline pinned Hadolint linter and report its specific policy findings.
license: MIT
---

1. Choose one authorized UTF-8 Dockerfile fixture under the approved workspace, with no more than 32 KiB.
2. Run the fixed policy with the [reviewed Linux amd64 release](../../tools/hadolint-dockerfile-policy/README.md).

   ```sh
   python3 -I -B tools/hadolint-dockerfile-policy/check.py --hadolint "$F1_HADOLINT" \
     --workspace "$AUTHORIZED_FIXTURES" --dockerfile Dockerfile
   ```

3. Report the actual rule codes, levels and locations. Exit 0 means a clean report, exit 1 means findings, and exit 2 means the input or runtime was refused. The checker sends the file to the isolated linter as stdin and leaves the source untouched. This policy reviews syntax and best-practice rules.
