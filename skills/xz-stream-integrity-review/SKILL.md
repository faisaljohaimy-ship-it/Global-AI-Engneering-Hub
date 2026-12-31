---
name: xz-stream-integrity-review
description: Check one approved offline XZ artifact against its expected decoded SHA-256 within an explicit byte and decoder memory limit.
license: MIT
---

1. Identify the approved `.xz` artifact, independently verified decoded SHA-256 and expected maximum decoded size. The input limit is 8 MiB, and the output cap is at most 16 MiB.
2. Use the reviewed runtime in `tools/debian-xz-integrity/README.md` in a no-network sandbox with the checkout and artifact mounted read-only:

   ```sh
   python3 -I -B tools/debian-xz-integrity/check.py --workspace "$AUTHORIZED_ARTIFACTS" \
     --runtime "$F1_XZ_RUNTIME" --sha256 "$EXPECTED_DECODED_SHA256" --max-bytes 1048576 artifact.xz
   ```

3. Report the observed decoded fingerprint and byte count when available. Exit 0 means the digest matched, 1 means a stream, limit or digest check failed, and 2 means scope or setup prevented the audit. The decoder's memory cap is 16 MiB. Decoded bytes are hashed in memory and never written to disk.
