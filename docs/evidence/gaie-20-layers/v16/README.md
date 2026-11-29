# GAIE OS V16 operational certification

The owner enabled GitHub ruleset `28337547` for the default branch. It
requires pull requests, blocks deletion and non-fast-forward updates, and
has no bypass actors. The required human review count is zero. The current
status-check list is empty and up-to-date-base checking is disabled.
[Effective ruleset](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/rules/28337547)

## Proposal adoption and receiving-base checks

A07 independently approved PR #44 for the exact two inactive proposal
documents. Head `2627ed1` had 11 successful initial jobs and a second
successful ownership check on leaving draft state. The checked merge tree
`a7d6ff52fc9f9c8dae0a3ca881180a7725a59b8b` was merged as `a94363e`
with parents `8f67de2` and `2627ed1`. All governance files and their
trusted executable dependencies have the same bytes as before the merge.
The GitHub human review count was zero. The distinct technical reviewer
record is bound to the exact checked documents.
[PR #44 and technical handoff](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/44#issuecomment-7257652898) ·
[Independent review](pr44-independent-review.json) · [Merge identity](pr44-merged-commit.json) ·
[Layer receipt revalidation](pr44-layer-rebind.json)

All seven post-merge main workflows succeeded and all ten required jobs
matched exact commit `a94363e`. The result passed the release script's workflow
and job metadata validators. This receipt does not represent publication.
[Exact main gate](pr44-main-gate.json) · [Exact job test totals](pr44-main-tests.json)

The inactive template has empty approval fields and no authorization
effect. Context7 stays locked to Claude Code. The owner or currently
authorized coordinator first needs a separate approved change to the
receiving-base policy and checker through the existing authorized lane.
That change must enforce a bound scope, independent review, expiry,
revocation, and the six completion gates. Scenario I remains gated.
[Ownership and Scenario H](ownership-and-scenario-h.json)

A02 reviewed the exact proposed ruleset update. The update adds all eleven
required GitHub Actions contexts from app `15368` and enables strict base
freshness. The owner-selected review and merge options stay as observed.
GitHub returned HTTP 403 for the update. A read-back showed zero required
contexts. The owner can edit the existing active ruleset directly, or use
an approved connection with `Administration: write` on this repository.
The repository still uses two-parent merges for the release path.
[Owner settings](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/settings/rules) ·
[Exact update body](ruleset-28337547-update.json) ·
[Effective settings JSON](ruleset-28337547-effective.json)

## Browser runtime qualification

A05 matched the original main workflow artifact to its GitHub SHA256.
A03 independently verified the raw measurements, the curated receipt,
23 bound source hashes, and the three pinned package locks. Chromium
159.0.8154.6 under Playwright 1.65.1 passed three localhost cases with
90 measured frame intervals. The three p95 values were 16.7, 16.7 and
16.8 ms against a 20 ms budget. The catalog qualification expires
2026-11-30 at 13:32:44.400 UTC. The catalog withdraws it after expiry.
This qualification covers developer browser QA. Production isolation is
a separate gate. No signed artifact attestation was checked.
[Original GitHub run](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/actions/runs/46266596217) ·
[Adoption receipt](playwright-artifact-adoption.json) ·
[Independent review](playwright-independent-review.json)

[PR #45](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/45)
uses head `5a8cd79`, receiving base `a94363e`, and checked merge tree
`e8778302972c82a87002455abcb293edd9a4423c`. Only the Playwright evidence
references and three evidence files changed. A07 confirmed that all five
raw layer receipts still match the candidate's bound source.
[Candidate layer revalidation](pr45-layer-rebind.json) ·
[Exact-head technical review](pr45-independent-rebind.json)

All eight PR workflows and their eleven required GitHub Actions jobs
succeeded. A standard two-parent merge pinned the reviewed PR head.
Main commit `b08325631beed3ec33f753580c93f4db182029fa` has the same
tree as the reviewed synthetic merge. All seven post-merge main workflows
and all ten required jobs passed on that exact commit. The two broad jobs
each ran 2,596 cases, with 113 skips, 15 expected failures and zero
unexpected failures.
[Exact PR gate](pr45-exact-gate.json) ·
[Merge identity](pr45-merged-commit.json) ·
[Exact main gate](pr45-main-gate.json) ·
[Exact job test totals](pr45-main-tests.json)

## Operational boundaries

Seven native lanes were used, including the coordinator. The five raw
hosted receipts for L01, L08, L14, L17 and L20 were revalidated against
the new main tree, with zero bound source changes. The six historical
plain-host digests remain on record. Nine layers need their formal receipts.

- A07 ran the two benign media cases skipped by the exact-main broad
  suite. The browser and voice probe succeeded. Rendering the granted test
  fixture produced two files that passed QA, with the existing reviewed
  Inter font supplied through the local test environment. The scoped run
  denied IPv4 and IPv6 while permitting required local IPC. The remaining
  strict case and the canonical L04 receipt were outside this result.
  [L04 scoped media proof](l04-scoped-media.json)
- A04 ran a new offline Factory/L06/L16 proof. It generated one disposable
  application, verified static results, exercised evidence drift and
  restoration across three processes, and verified SQLite WAL refusal
  and revalidation without writes to the audited target.
  A04 repaired generated-source verification on a reviewed isolated branch
  at `d2fa51b`. Three targeted tests passed on that head and the changed-file
  scan reported zero findings. Source binding now uses the
  existing Factory reader without a new SDK dependency. The branch needs
  renewed Factory, build/upgrade and L15 receipts before adoption.
  [Factory receipt](factory-offline-recovery.json) ·
  [Reviewed Factory repair](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/commit/d2fa51b6fec0da4cdf04b6b6ee89db1fba8a5543)
- A05 confirmed five Vercel domain bindings with no explicit branch or
  custom environment selection. The builds' root directories and Git
  deployment rules remain unavailable. It verified that the SDK refuses
  deployment eligibility for the local Wow-bus candidate, and that the
  previous Chromium qualification expires as dictated by its policy.
  The two archived exact-main jobs independently show 82/82 declared L11
  cases passing, including 13/13 for Scenario G. The 13 declared source
  hashes match the new tree. The historical logs lack the per-case source
  imports, runtime profiles, and interface probes of the canonical verifier.
  [Integration checks](integration-probes.json) ·
  [Exact hosted case inventory](l11-hosted-inventory.json)
- A03 ran the exact Headroom integration case missing from archived L19
  coverage using the existing reviewed 0.45.0 distribution and its pinned
  dependencies. The direct confirmation completed in 1.213 seconds with
  one pass and subprocess exit 0. The test proved lossless synthetic JSON
  compression and source retrieval under mandatory no-IP seccomp. The
  frozen budget suite remains outside this receipt.
  [L19 scoped Headroom proof](l19-headroom-positive.json)
- A03 verified that the documented raw Scenario H measurement is absent.
  The existing gate requires the original raw file with the recorded SHA.
  A new cohort would require an independently reviewed event verifier and
  authentic per-agent telemetry on an admitted host. This session has one
  coordinator and six specialist slots. It exposes no per-agent token exporter.
  [Scenario H status](ownership-and-scenario-h.json)
- The V15 hosted synthetic media boundary remains valid against the
  unchanged media wrapper. SEC-17 requires enforcement and a current
  real-production media/browser proof under admitted filesystem and
  network isolation. The local A06 draft adds fail-closed browser and media
  checks and exercises the QA wiring with real local binaries under a
  process-only harness. Full Governor QA still needs approved pinned FFmpeg
  and FFprobe on a full host, and production Chromium needs an approved
  profile compatible with existing resource limits.
  [V15 hosted boundary](../v15/media-hosted-boundary.json) ·
  [V16 draft and exact checks](media-isolation-draft.json) ·
  [Scoped draft branch commit](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/commit/2ab44d8a52bdce2e6a18e3b11e24799082f56034)
  A06 verified the official FFmpeg 9.1 source archive by its pinned SHA256
  and the project's PGP signature. The free Noble package lacked a current
  security fix. The verified upstream archive provides source provenance.
  Compilation, output digests, dependency and license approval, and the
  positive full-isolation media proof are pending. A02 independently
  rechecked the archive hash and reviewed the proposed LGPL-only QA scope,
  which excludes the existing libx264-dependent render path. The catalog
  remains at discovery status.
  [FFmpeg source provenance](ffmpeg-source-provenance.json)

A07 independently rebound the scoped L04, L11 and L19 records to main
after #45. The L04 render and QA action seals, 13 declared L11 sources,
and eight L19 sources matched the exact tree. The Playwright evidence
update did not change those source paths.
[Current scoped source verification](pr45-scoped-rebind.json)

The nine outstanding formal layer receipts are L03, L04, L06, L09,
L11, L12, L16, L18, and L19. L03 needs admitted orchestration metrics;
L04 needs its complete strict media and control-plane profile; L06 and L16
depend on Scenario I. L09, L12, and L19 include frozen or protected
verification scope. L11 requires the canonical direct receipt. L18 requires
the production media boundary described above.
[V15 layer matrix and closure scopes](../v15/README.md#layer-gates)

The stable published release remains engineering-os-v0.1.4. Formal
assurance, production isolation, protected native acceptance and release
provenance keep engineering-os-v0.2.0 pending.
[Published releases](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/releases)
