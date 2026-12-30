---
name: buildifier-build-format-review
description: Check canonical Bazel BUILD formatting with pinned Buildifier in a read-only offline namespace.
license: MIT
---

1. Select one authorized root `BUILD` or `BUILD.bazel` UTF-8 fixture, up to 16 KiB. Use the reviewed [Buildifier Linux amd64 release](../../tools/buildifier-format-check/README.md).
2. Run the fixed formatting check.

   ```sh
   python3 -I -S -B tools/buildifier-format-check/check.py --buildifier "$F1_BUILDIFIER" \
     --workspace "$AUTHORIZED_FIXTURES" --build-file BUILD
   ```

3. Report the observed match, drift or refusal and the reported line or canonical SHA-256. Exit 0 confirms canonical text, exit 1 reports the first drift, and exit 2 requires a valid bounded file or runtime. The check leaves the source unchanged and uses only Buildifier's syntax parser and formatter.
