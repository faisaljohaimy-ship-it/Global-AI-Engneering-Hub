---
name: elf-build-linkage-review
description: Check the architecture, declared dynamic libraries and runtime search paths of one Linux ELF build artifact using static PyELFTools inspection.
license: MIT
---

1. Identify one approved ELF build artifact, the expected machine and the approved library and runtime search-path entries. Provide each allowed entry as an explicit flag.
2. Run the hash-locked runtime from `tools/python-elf-linkage/requirements.lock` with the artifact read-only and network disabled:

   ```sh
   "$F1_ELF_PYTHON" -I -B tools/python-elf-linkage/check.py --workspace "$AUTHORIZED_ARTIFACTS" \
     --machine EM_X86_64 --allow-needed libc.so.6 fixture.elf
   ```

3. Report the declared libraries, search paths, machine and any unexpected entries. Exit 0 means the metadata matches the constraints, 1 means a constraint failed, and 2 means the input or runtime prevented inspection. The check reads ELF metadata without starting the artifact or predicting which library files a runtime loader will resolve.
