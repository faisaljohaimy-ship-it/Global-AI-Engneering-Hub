# Essential PR55 reconciliation

The owner requested repair, merge and publication, with secondary improvements
deferred. PR55 contains changes missing from main and has conflicting, unsigned
history. Recover the essential corrections on a new branch from the signed main
commit; preserve the original branch and its remaining work.

## Source identity

- Reviewed main: `d1d4862456649298269ac027a0e941e5ee515156`.
- Original PR55 head: `a6c5e5c65e141ee253c1c3af3d8473e9dc3d03b2`.
- Common ancestor: `552abe6ca32b7d4420d0f8b9a4992d1c31581027`.
- Keep Engineering OS `0.2.1`; the SDK's additional installed-capability API has
  its own `1.1.0` version. Existing product pins and deployment identities remain
  independent.

## Recovery scope and acceptance

| Area | Required behavior | Regression evidence |
| --- | --- | --- |
| Registration | Stage file writes, publish the manifest last, detect stale plans and intervening edits, and preserve data on ordinary failure. | `tests/test_link.py` |
| SDK | Return installed capabilities only after integrity verification; preserve target and manifest boundaries. | `tests/test_sdk.py` and existing SDK boundary tests |
| Installation evidence | Bind a successful native-session record to the current source and retain explicit pending status when no matching session exists. | `tests/test_gaie_install_scenario_i.py` |
| Build publication | Stage output and refuse occupied or concurrently changed publication targets. Preserve current parsed HTML validation. | `tests/test_build_engine.py` |
| Layer acceptance | Bind exact successful scenario cases; preserve method totals, subtest events and failures. Expected failures and skips do not prove scenario success. | `tests/test_layers.py`, `tests/test_layer_scenarios.py`, `tests/test_contracts.py` |
| Release assurance | Bind repository, workflow attempt, required jobs, independent review and a genuine two-parent main merge with one matching merged PR. | `tests/test_release_engine.py`, `tests/test_release_provenance.py` |
| Media inputs | Permit local file and pipe inputs through an explicit FFmpeg/ffprobe protocol allowlist. | `tests/test_video_pipeline.py` |

## Integration boundaries

Preserve the current OpenRouter completion repair, HTMLParser protections, skill
fabric and installation hashes, all nine dependency locks, Hub builder and public
asset manifest. Do not replace current files with old branch snapshots when both
sides changed. Keep protected component ownership unchanged.

Refresh affected source-bound evidence only through its actual
producer. Keep historical evidence dates and native-host limitations. A source
digest update alone is not a new runtime measurement.

The original PR retains the deferred memory cache, orchestration metrics,
incremental test planner, CI duplication/cache changes, historical receipt
archives, activation receipt schema expansion and unrelated documentation refreshes.
The current measured activation receipt and its producer keep their original schema
and bytes. This successor does not claim
that every original PR55 change has been merged.

## Delivery gates

Require independent review, focused regressions, the existing mandatory checks on
the exact signed PR head, and the required Hub preview before merge. After merge,
verify the exact main workflows and production source identity. Preserve release
and product isolation gates: a Hub deployment does not attest to a private
product's repository connection or deployment. Do not move an existing version
tag, bypass branch rules or relax an evidence validator to publish.
