---
name: bash-script-lint-review
description: Audit one authorized Bash script for ShellCheck diagnostics such as unsafe word splitting, with read-only static analysis.
---

1. Identify the Bash script referenced by the request. Confirm it is within the authorized checkout.
2. Use the [pinned ShellCheck executable](../../tools/shellcheck-bash-lint/README.md) and run `python3 tools/shellcheck-bash-lint/check.py --binary <reviewed-binary> --workspace <authorized-dir> --entry <relative-script>`.
3. Report each diagnostic code and location, and explain the smallest correction. For SC2086, preserve the intended argument boundaries rather than applying quoting blindly. Do follow-up checks using a throwaway copy when a candidate correction is requested.
4. Keep the check static and scoped to the selected file. Separately verify behaviors that depend on sourced code or external commands.
