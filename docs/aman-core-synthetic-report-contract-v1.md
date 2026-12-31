# AMAN Core — synthetic report contract v1.0

Status: **verified offline/static proof; not a deployed shared service**. This document defines one reusable report data contract, not a shared execution environment. AMAN and Fire remain independent applications and deployment targets.

## Version and source of truth
- Starter package: AMAN Core Business Starter v0.2.
- Contract version: `1.0`; manifest format: `aman-core-proof/1`.
- Capability identifier: `business.report.summarize`.
- Canonical fixture: `synthetic-report.json`, 2,031 bytes, SHA-256 `89d101b07659b044ac5fc07a0bcd3c34f4f3e5a658a911b5072874e2282a80a7`.
- Exact envelope: `{version, capability, result: {synthetic, reviewRequired, metrics}}`. Each metric contains `metric`, `status`, `ready`, `total`, `rate`, `sources`, and `observations` (each observation has source, ready, total). Rates and counts use numbers or explicit null, not inferred text.

## Golden synthetic fixture
| Metric | Status | Ready | Total | Rate | Source(s) |
| --- | --- | ---: | ---: | ---: | --- |
| SIM-VALID | ok | 10 | 12 | 83.3 | SIM-01:row-2 |
| SIM-ZERO | ok | 0 | 12 | 0 | SIM-01:row-3 |
| SIM-MISSING | missing | null | null | null | SIM-01:row-4 |
| SIM-CONFLICT | conflict | null | null | null | SIM-01:row-5; SIM-02:row-8 |
| SIM-DENOMINATOR-ZERO | undefined | 0 | 0 | null | SIM-01:row-6 |

Preserve original observations, including 10/12 and 9/12 in SIM-CONFLICT, ready null/total 12 in SIM-MISSING, and 0/0 in SIM-DENOMINATOR-ZERO. Zero is not missing. Conflicts must not be silently resolved. Display `synthetic:true` and `reviewRequired:true` explicitly in both Arabic and English; no operational approval is implied.

## Consumer boundary
Each project independently renders the same immutable, versioned synthetic fixture using its own UI and design/export adapter. There is no shared account, record database, hidden endpoint, privileged tool, or system execution. Do not copy unrelated application code or share employer records, credentials, or user data. Scope future consumer changes to this single approved fixture. Other projects must opt into a declared compatible contract version and keep independent views and deployment.

## Acceptance and release
- Verify byte digest before use. The producer is run once per fixture version; renderers must not change values or regenerate conflicting data.
- For the selected consumer's UI, CSV, PDF and editable PPTX where supported, extract actual output values, status, source identifiers and observations. All five metrics, explicit nulls, zero and conflicting observations must agree with the same canonical source. Verify both language directions, mobile viewport behavior, pagination and no clipped content; inspect rendered PDF and native PPTX text/table structure, not a filename or hash alone.
- Treat an omitted row, missing disclosure, mismatched source or silent conversion to zero as a failed acceptance test. Keep the consumer's existing functionality when the fixture is unavailable.
- Maintain separate release versions. A breaking contract change requires a new version and acceptance across the approved consumers. No production linkage claim before independent evidence for the exact release.

## Evidence and current limitations (2026-12-29)
- Starter package passed 26/26 offline tests. The canonical 2,031-byte artifact was displayed in two exact static proof previews, AMAN `87e9090fc967d32131ebbbcffc9f862b2ca4d7ed` and Fire `5e5a8ca653926f01fedce2aacb5f9136cc2cb880`; 10/10 compared metric objects matched, including sources and observations.
- A separate temporary local fixed synthetic-only test had 10/10 acceptance checks; the listener was closed afterward. It does not prove a retained service, credentials, or live production integration.
- Fire's independent production #46 manager report changes do not consume this fixture; those use separate synthetic administrative examples. AMAN and Fire production integration remains unverified.
- Next milestone: one independently reviewed static consumer adapter for the approved fixture with actual UI/PDF/PPTX output acceptance. Any future live business-data integration requires a separate narrow design, appropriate data permissions and privacy review. This document adds no runtime dependency or network access.
