---
name: minisign-artifact-verification
description: Verify one approved offline artifact against its detached Minisign signature and an independently trusted public key.
license: MIT
---

1. Identify the approved artifact, detached Minisign signature and public key file. Confirm the key's identity or fingerprint using the operator's trusted source. The verifier does not establish which publisher or account owns a key.
2. Run from the reviewed Hub checkout in a no-network sandbox with the input workspace read-only and private temporary storage. Use the exact runtime described in `tools/minisign-artifact-verifier/README.md`:

   ```sh
   python3 -I -B tools/minisign-artifact-verifier/check.py --workspace "$AUTHORIZED_ARTIFACTS" \
     --minisign "$F1_MINISIGN" --signature artifact.minisig --public-key trusted.pub artifact
   ```

3. Report verification status and the three input fingerprints. The tool requires prehashed Minisign signatures over one artifact of at most 16 MiB. Exit 0 means the artifact verified with the supplied key, 1 means verification failed, and 2 means the audit could not complete. The audit does not create signatures or read private key files.
