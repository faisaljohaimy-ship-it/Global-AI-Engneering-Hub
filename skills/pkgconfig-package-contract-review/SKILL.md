---
name: pkgconfig-package-contract-review
description: Audit one pkg-config package's version and public and private requirements with a fixed local pkgconf metadata directory.
---

1. Confirm the authorized directory containing only its reviewed `.pc` files and the expected JSON fields `package`, `version`, `requires`, and `requires_private`. The two requirement fields are arrays of pkgconf's printed dependency expressions.
2. Run `python3 tools/pkgconf-contract/check.py --binary <reviewed-pkgconf> --workspace <authorized-dir> --directory <relative-pc-directory> --contract <relative-json>` using the [reviewed pkgconf build](../../tools/pkgconf-contract/README.md).
3. Report the version and requirement differences. Exit 0 means the contract matches and dependencies resolve locally. Exit 1 indicates metadata drift or an unavailable declared dependency. Exit 2 indicates invalid or unavailable inputs.
4. Restrict conclusions to text metadata and local dependency compatibility. Compiler flags, binary linkage and package installation require separate checks.
