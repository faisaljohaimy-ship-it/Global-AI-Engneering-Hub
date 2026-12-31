---
name: debian-package-metadata-review
description: Check the package name, version and architecture of one approved Debian binary package without installing it or extracting archive members.
license: MIT
---

1. Identify the approved `.deb` fixture and the exact expected `Package`, `Version` and `Architecture`. This workflow supports bounded plain or gzip-compressed control archives.
2. Use the pinned runtime described in `tools/debian-binary-package-contract/README.md` in a no-network sandbox with a read-only input workspace and private temporary storage:

   ```sh
   python3 -I -B tools/debian-binary-package-contract/check.py --workspace "$AUTHORIZED_ARTIFACTS" \
     --runtime "$F1_DPKG_RUNTIME" --package sample-widget --version 1.0-1 --architecture all sample.deb
   ```

3. Report the observed and expected metadata. Exit 0 means the fields matched, 1 means the fields differed, and 2 means the input, scope or runtime prevented the check. The command reads the control stream in memory and does not install the package, run maintainer scripts, or extract its payload.
