---
name: python-wheel-artifact-review
description: Audit one authorized Python wheel's RECORD digests, package metadata, and compatibility tags without installing the artifact.
---

1. Confirm the wheel path and authorized workspace. Use a local candidate artifact and the [reviewed PyPA runtime](../../tools/python-wheel-artifact/README.md).
2. With a clean environment in a read-only, no-network sandbox, run `PYTHONPATH=<reviewed-runtime> python3 -B -P tools/python-wheel-artifact/check.py --workspace <authorized-dir> --entry <relative-wheel>`.
3. Report the declared distribution, version and tags, the number of verified files, and any mismatch found. Exit 1 marks an invalid artifact. Exit 2 means validation was unavailable.
4. Keep the artifact untouched. Verify its trusted release digest and provenance separately when required. This check compares the wheel's contents with its own manifest and does not install or import the package.
