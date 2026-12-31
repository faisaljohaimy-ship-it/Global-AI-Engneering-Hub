---
name: npm-sbom-inventory-review
description: Generate a local CycloneDX inventory from an npm lockfile and verify that required dependency package URLs are present. Use for an explicit npm SBOM inventory acceptance check.
---

1. Identify the authorized single-package `package.json` and tracked npm lockfile for the release candidate. Obtain expected dependency names and versions from the release or dependency contract.
2. Use the reviewed CycloneDX npm tool in a temporary read-only sandbox. It reads the two package files, needs no registry connection, and runs without dependency scripts. Use exact package URLs such as `pkg:npm/example@1.2.3` for the expected components.
3. Report the candidate revision, source lockfile, CycloneDX output version, distinct component count, and any missing package URLs. A wrong version counts as missing for an exact package URL. Confirm that the inventory covers the requested package and environment before using it as release evidence.
4. The inventory scope is the npm lockfile. Record separately any runtime, system, or vendored components that require other evidence, and run the required dependency audit.
5. For the isolated synthetic regression, run `python3 scripts/probe_npm_sbom_inventory.py TOOL_INSTALL_ROOT NPM_CLI`. Tool provenance and exact setup are in [the CycloneDX inventory tool](../../tools/cyclonedx-npm-inventory/README.md).
