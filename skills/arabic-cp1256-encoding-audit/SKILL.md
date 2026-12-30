---
name: arabic-cp1256-encoding-audit
description: Compare an authorized Arabic Windows-1256 text snapshot with an expected UTF-8 digest using an isolated pinned GNU iconv runtime.
---

1. Confirm the snapshot is a Windows-1256 file and the user or test fixture has supplied an independently trusted SHA-256 for the intended UTF-8 bytes. Line endings and punctuation are significant.
2. Use the four pinned files from the package releases in `tools/glibc-arabic-encoding/runtime-lock.json`. Pass the trusted private runtime path, authorized workspace, relative snapshot and expected digest to `tools/glibc-arabic-encoding/check.py`.
3. Report whether the digest matches. Exit 1 means mismatch or prohibited control bytes, and exit 2 means the input scope, runtime or sandbox was unavailable. The verifier leaves the source untouched and returns digests and lengths without printing the text.
