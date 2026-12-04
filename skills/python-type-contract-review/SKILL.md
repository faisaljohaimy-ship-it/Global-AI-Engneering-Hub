---
name: python-type-contract-review
description: Check the static consistency of annotations in a single self-contained Python source or stub with Astral ty.
license: MIT
---

1. Confirm that the authorized local Python file is synthetic, public or redacted and under 64 KiB. Identify the function or type contract under review. Keep this check to standard-library or self-contained annotations.
2. Verify the pinned ty Linux x86_64 binary. Use a read-only path for the executable and regular input files without symlinks. In a no-network sandbox with a ten-second limit, run python3 tools/python-type-contract/check.py TY_BINARY WORKSPACE FILE. The adapter supplies a disposable Python 3.12 configuration and an empty third-party package environment.
3. Report the exit code and diagnostic rule and position. Exit 0 means ty found no errors, exit 1 means diagnostics failed this check and exit 2 means the input or execution was unusable. The probe parses the file without executing it and does not check project-level dependencies or runtime behavior.
