# Two-record offline OSV advisory review

This adapter uses [OSV-Scanner v2.7.1](https://github.com/google/osv-scanner/releases/tag/v2.7.1) at source revision `02f96a40691c2d155fdda799af436e111231e365`, under [Apache-2.0](https://github.com/google/osv-scanner/blob/02f96a40691c2d155fdda799af436e111231e365/LICENSE). Retain the Linux x86-64 published executable read-only. Its SHA-256 `fb7dab19a8bd9bbe5c3189f09d4b7ee1820c9553a23bac202648a56efd2f6ee8` matched the publisher SHA256SUMS and the release asset digest. The embedded build commit matches the source revision.

The local profile uses two fixed public advisory records. Save the exact same bytes under the names below in a private setup directory. The adapter checks their digests before generating the two minimal database archives used by the scanner.

| Record | Input file | SHA-256 |
| --- | --- | --- |
| [PyPI idna](https://api.osv.dev/v1/vulns/GHSA-jjg7-2v4v-x38h) | `PyPI-idna.json` | `845ad418d6dc21cb6042374f4c0f83f1be81108b168bea1a4343f20107daf4e0` |
| [npm semver](https://api.osv.dev/v1/vulns/GHSA-c2qf-rxjj-qqgw) | `npm-semver.json` | `8948e133ed06a623af688fca3d0495e99e0bb4a271a532df0ec634fa88b98188` |

The checker generates one CycloneDX document from explicit synthetic coordinates and runs OSV-Scanner with `--offline`, `--no-resolve`, and the SBOM plugin only. An empty Bubblewrap root exposes the binary, synthetic SBOM, pinned databases, and temporary storage. The adapter sets `OTEL_SDK_DISABLED=true`, clears the environment, and disables networking. The result is scoped to these exact two records, so an unmatched coordinate is not an ecosystem-wide vulnerability determination.

```sh
python3 -I -B scripts/probe_osv_offline_advisory.py "$F1_OSV_SCANNER" "$F1_OSV_RECORDS"
```
