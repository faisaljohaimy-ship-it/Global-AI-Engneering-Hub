# Offline SPDX SBOM provenance check

The checker uses [Anchore Syft 1.57.2](https://github.com/anchore/syft/releases/tag/v1.57.2) under [Apache-2.0](https://github.com/anchore/syft/blob/1a72047fd46c72e0a12ee77e24b23d2316753d08/LICENSE). The Linux amd64 release archive SHA-256 is `ad92bd3ec1b94a3df01d4d0aec199afa9c42b72e86da436ff5f837914d32706b`. It matched the publisher checksum file and the official GitHub release asset digest.

Retain only the regular executable `syft` from the verified archive, mode `0500` or `0555`, in the private runtime. Its SHA-256 is `17cc40c1e40dbfdeb8c84b6d9928909bceb793f22e8a8023ef408625f1d96ec5`. The recorded embedded source commit is `1a72047fd46c72e0a12ee77e24b23d2316753d08`.

The verifier checks the supplied document's digest and namespace before running a fixed SPDX-to-Syft JSON conversion in a Bubblewrap namespace with an empty root. Only the approved executable, the input snapshot, minimal devices, and temporary storage are visible. The tool's acceptance covers exact package name, version and package URL preservation, not supplier authenticity or SBOM completeness.

Run the isolated synthetic acceptance check with the exact runtime:

```sh
python3 -I -B scripts/probe_spdx_sbom_provenance.py "$F1_SYFT"
```
