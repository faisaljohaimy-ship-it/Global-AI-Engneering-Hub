---
name: spdx-sbom-provenance-review
description: Audit the expected namespace and digest of an offline SPDX 2.3 JSON SBOM and verify that Syft preserves its package coordinates.
license: MIT
---

1. Identify the approved synthetic or public SPDX 2.3 JSON document, its independently expected SHA-256 and namespace. Use a document no larger than 256 KiB with one package URL per package and no external document references.
2. Run the reviewed Syft runtime from `tools/syft-spdx-provenance/README.md`. The checker binds only the binary and the input snapshot into an empty no-network sandbox:

   ```sh
   python3 -I -B tools/syft-spdx-provenance/check.py --workspace "$AUTHORIZED_ARTIFACTS" \
     --syft "$F1_SYFT" --sha256 "$EXPECTED_SHA256" --namespace "$EXPECTED_NAMESPACE" inventory.spdx.json
   ```

3. Report whether the namespace and digest matched, the package count, and whether Syft preserved package names, versions and package URLs. Exit 0 passes, 1 means the expected provenance or coordinates differed, and 2 means the audit could not complete. This reads a supplied SBOM without scanning a filesystem or contacting a registry.
