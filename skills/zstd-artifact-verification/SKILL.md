---
name: zstd-artifact-verification
description: Verify the decoded SHA-256 and size of one authorized Zstandard frame without writing decoded data. Use for explicit Zstd artifact digest or size verification.
license: MIT
---

1. Identify one approved synthetic or public `.zst` file, its independently recorded decoded SHA-256, and the maximum decoded size. The file must contain one standard frame with a declared decoded size.
2. Run from the reviewed Hub checkout under a read-only, no-network sandbox. Provide the reviewed Linux x86-64 Zstandard 1.6.0 library described in `tools/zstd-frame-artifact/README.md`:

   ```sh
   python3 -I -B tools/zstd-frame-artifact/check.py --workspace "$AUTHORIZED_FIXTURE_DIR" \
     --library "$F1_ZSTD_LIBRARY" --sha256 "$EXPECTED_DECODED_SHA256" --max-bytes 1048576 artifact.zst
   ```

3. Report the decision, decoded byte count and digest when available. Exit 0 means the digest matched. Exit 1 means the digest differed or the frame was rejected. Exit 2 means input scope or setup prevented the audit. The checker never writes decoded data or extracts archive members.
