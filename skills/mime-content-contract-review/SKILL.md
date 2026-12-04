---
name: mime-content-contract-review
description: Verify the content-derived MIME type of one approved artifact with Debian file and a reviewed libmagic database.
license: MIT
---

1. Identify one approved synthetic or public file, its expected MIME type and a read-only workspace. Keep the file within the 4 MiB limit.
2. Use the reviewed runtime from `tools/debian-mime-contract/README.md` in a no-network sandbox with a read-only workspace and a private temporary directory:

   ```sh
   python3 -I -B tools/debian-mime-contract/check.py --workspace "$AUTHORIZED_ARTIFACTS" \
     --runtime "$F1_FILE_RUNTIME" --expect image/png artifact.png
   ```

3. Report the detected and expected types. Exit 0 means they matched, 1 means the content matched a different type, and 2 means the audit could not complete. The check uses only file content. It does not verify that application-level file contents are valid or unpack archives.
