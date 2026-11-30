# GAIE OS — resume page for the final integration

## Post-#54 integration checkpoint, 2026-11-30

The `codex/gaie-54-v23-integration` candidate preserves merged PR #54 at
`552abe6ca32b7d4420d0f8b9a4992d1c31581027` and both source histories from
PRs #50 and #51. The reconciliation commit `d4507d4` retained #54's Scenario I
receipt during conflict resolution. The refreshed receipt binds 34 offline
bootstrap steps to that clean source. Native Claude Code discovery is pending.

The candidate fixes changed-test selection when staged and unstaged edits
cancel out, and rechecks installed capabilities before committing a
registration. The automatic CI workflows share one complete Python run.
Manual operating-system runs retain the suite, and browser jobs still use
their locked installations.

PR #32 remains under the approved Context7 transition. PR #53 remains on its
separate governance branch pending resolution of the trusted-base ownership
check. Review this candidate and its exact-head checks before merge. Follow the
[release checklist](RELEASE_CHECKLIST.md) for merge-commit evidence and publication.

## Gap closure follow-up, 2026-11-30

[PR #50](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/50)
integrated the V21 and architecture candidates at `cf623504`, based on
`main` at `9cf40556`. GitHub posted 11 successful checks on the PR head.
At this checkpoint the draft had no submitted review. The seven push workflows
on `9cf40556` covered the discovery commit. Release evidence must come from the
actual integration merge.

- CI receipt validation compares declared repository identities and retains the
  exact attempt when supplied. Published Release Provenance reads the jobs of
  the selected GitHub Actions attempt and verifies the associated merge PR.
- Four Upgrade test fixtures now use the runner's configured temporary
  directory. Factory still applies its existing trust rules to suite roots.
- [Public project source verification](../../evidence/gaie-20-layers/v23-project-skill-adoption.json)
  records three exact public default-branch trees. Each contains two
  source-matching files for the pinned `skill:hub-capabilities`. Engineering SDK
  adoption, native host execution, and production deployment still require
  project-specific evidence.
- The #50 evidence validated 17 layer receipts. L01 needs a receipt produced
  under component ownership. L09 needs its complete suite on a full-tier
  runner. L16's formal receipt failed; the hosted Scenario A and the isolated
  B and I results cover their recorded scopes. Scenario H still needs a fresh
  measured cohort. Scenario I requires a fresh authenticated Claude Code
  stream with positive reported output-token usage.
- SEC-17 still needs filesystem and network isolation measured on an actual
  production media worker. Context7 remains with Claude Code in PR #32. The
  administrative rule edit returned HTTP 403; ruleset 28337547 still has all
  branches in scope, 13 bypass entries, and no effective required check contexts.
  PR #7 still fails Component Ownership on its remote head.

## Architecture hardening follow-up

The follow-up branch starts from the reviewed CI baseline `d926039` of PR #48.
The branch keeps deployment and hosted test results distinct from local test receipts.

- Factory stages generated projects inside the granted workspace and publishes
  only a completed build. Failed source or evidence work leaves the destination
  eligible for retry. Selective project registration stages its file changes,
  restores them after ordinary apply errors, and reports competing edits.
- FFmpeg and FFprobe local inputs use a file and pipe protocol allowlist. SEC-17
  still requires filesystem and network isolation measured on a production media worker.
- Scenario H uses actual first-parent merge topology for new Git evidence. The
  historical cohort remains unchanged. Scenario I rejects an incomplete or
  unrelated session stream and records fresh offline install evidence. The
  live cohort and model-backed discovery session still need their own evidence.
- Release eligibility requires distinct review identities. The L20 aggregate
  binds each approved item to the release commit. Release provenance requires
  the exact two-parent main merge, successful original push runs, and a
  separately fresh advisory audit.

The owner-authorized ruleset update remains blocked by the administrative API.
Keep the reviewed candidate available until the branch has exact-head CI and
independent review. Production release requires the active governance, runtime
evidence and post-merge gates listed in the release checklist.

## V21 integration, 2026-11-30

[PR #48](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/48)
integrates seven isolated execution lanes from verified main
`58c543d1eca7833cdd74e16af3d787c410812808`. The [V21 evidence](../../evidence/gaie-20-layers/v21.json)
records source revisions, scope, and pending gates. The
[GitHub readback](../../evidence/gaie-20-layers/v21-github.json) records the
observed checks and rules at that checkpoint.

- Main passed all seven push workflows, covering ten jobs. The eleventh intended
  context, exclusive component ownership, applies to pull requests. Require all
  eleven on the integration head before merge and repeat the seven main
  workflows on the exact merge commit.
- The independent SDK is at 1.1.0. Projects can inspect locally verified
  installations through the SDK CLI and MCP. The three registered public
  projects passed strict verification at their existing pins.
- The activation sweep exercised all 24 registered engines through scoped
  grants. Layer verification and acceptance receipts record skips and missing
  case results explicitly. See [layer verification](LAYERS.md).
- The Scenario H historical snapshot remains valid for its recorded cohort.
  A live wave still needs measured inputs. Scenario I local provisioning and
  receipt checks passed. Fresh native Claude Code invocation is pending.
- SEC-17 stays open. The [isolation receipt](../../evidence/gaie-20-layers/v21-sec17.json)
  distinguishes the local scrub, synthetic CI isolation, and production
  deployment identity. Production worker filesystem and network isolation
  still needs measured evidence.
- [PR #32](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/32)
  remains an open draft under the current component ownership policy. See the
  [ownership handoff](COMPONENT_OWNERSHIP_HANDOFF.md) for exact-revision gates.
- PR #7's exact trusted-base repair is `dea627cd7ffd9e156f7e847206838face3729215`
  and passed an independent check locally. The rule still covers its Dependabot
  branch. Ruleset `28337547` currently requires zero check contexts and has
  thirteen bypass actors. The requested V19 script and local commit `e242dcf`
  were unavailable in the accessible sources. The V21 policy draft awaits
  authorization as the replacement for V19.
- `engineering-os-v0.2.0` remains unpublished. Advance through the
  [release checklist](RELEASE_CHECKLIST.md) after the release gates pass.

## V12 active integration

PR #31 merged into `main` at `a738357`. Two CI workflows on that SHA reported
the same five failures from the synthetic audit and SQLite fixtures. The new
`codex/v12-final-integration` branch starts at that exact `main`, preserves
the #37, #40 and #41 histories and restores their reviewed corrections.
It also incorporates the independently tested media environment scrub while
the production isolation finding SEC-17 stays open. The current `main`
already contains the protected ownership workflow, policy and checker.

The [V12 coordination ledger](V12_COORDINATION.md) lists the path ownership,
dependencies and handoff protocol for the independent session. The preserved
[Codex handover](HANDOVER_CODEX_V10.md) and [V10 evidence](../../evidence/gaie-20-layers/v10-recovery.json)
record earlier exact-source checks. Their PR statuses are historical. The
original [Claude handover](HANDOVER.md) records its saved work at shutdown.

> **Safe shutdown, 2026-11-28 14:15Z (owner order).** All work of this session is stopped and saved.
> The current state (lanes and their pushed heads, PR status, open findings, owner decisions and the
> exact resume steps) is in [HANDOVER.md](HANDOVER.md). Read it first.


This page is the pick-up point for the last stretch of the twenty-layer work. It is
hand-written and updated at the end of every stage, then pushed. A new session resumes
from this page and the branch, not from any conversation.

Last updated: 2026-11-28, stage 4 (lanes landing, all five reviews in).

## V10 architectural recovery checkpoint

The independent Codex delivery from #37 at `268bbb5` combines cleanly with
#31 at `78cdf84`. The #31-owned files remain at the integration revision.
The combined registry resolves 24 engines, 127 governed actions, and all
20 existing layer contracts. Layer execution evidence follows its own gates.

The #37 workflow and Git audit fixes are in `132da46`. The workflow requires
the policy and checker on its exact trusted base. The bootstrap branch contains
those files for review. A Claude-authorized branch must install the protected
workflow after that review.

The [Codex handover](HANDOVER_CODEX_V10.md) records verification and remaining
release gates for #37.
The [evidence record](../../evidence/gaie-20-layers/v10-recovery.json) names
the precise source used for each check.

## Where the work lives

| Item | Value |
|---|---|
| Single final integration branch | `claude/eager-feynman-kztjo4` |
| Pull request | #31 (draft), base `main` |
| Supersedes | #27 (`claude/gaie-20-layer-integration`) and #30 (`codex/master-security-hardening-20261128`) |
| Base | `main` at `65c84fe` |

#27 and #30 stay open only as sources. Nothing is merged into `main` from them directly:
their commits reach `main` through #31.

## Lineage of the branch

| Commit | What it is | Evidence |
|---|---|---|
| `0986919` | #27 at `b7097df` merged onto `main` `65c84fe`. Two Motion Lab test conflicts took `main`'s stricter ID-level checks, byte-identical to the reconciliation reviewed in #30 (`8a1bb60`). | 9 of 9 GitHub checks green on `0986919` |
| `7aedd71` | #27 at `7f77665` merged in: digital shows scene kit, cinematic edition 2, SEC-08 fix. Clean merge. | CI on this commit: see #31 |

Merged at `ff3368e`: the security hardening of #30 (`df35563`), resolved locally as `077a934`, `79a5e8d`, `30c7bfd`, `e3f4c8d`. Four files conflict with the
later wave-2 work (`engineering_os/control_plane.py`, `engineering_os/governor.py`,
`prompts/MASTER_BUILD.md`, `sdk/engineering_sdk.py`). Resolution keeps both sides; where
they disagree the stricter, fail-closed behaviour wins.

## Coordination with the earlier session

The session that built #27 was told on 2026-11-28 that #31 is the only integration
branch. Split of work:

- It keeps only what it already had in flight: the cinematic and digital-shows edition 2
  work (`engineering_os/video_pipeline.py`, `packages/digital-shows/`,
  `tests/test_digital_show*`, `tests/test_video_pipeline.py`), pushed to its own branch.
- Everything else listed under "Open items" is done here.
- Each new head of `claude/gaie-20-layer-integration` is merged into this branch. Check
  with `git fetch origin claude/gaie-20-layer-integration && git log --oneline HEAD..FETCH_HEAD`.

## Team at work (stage 2)

Each lane is one specialist role from `governance/agent-roles.json`, working in its own
git worktree on a local branch `gaie/r-<lane>` cut from the working base (this branch
plus the resolved #30 merge). A lane edits only the paths it owns; anything else goes
through a written request to the owner of that file. Lanes are merged here one at a
time after the gate (owned paths, secret scan, tests, `hub.py audit`), then pushed.
Local lane branches are not on GitHub until they are merged, so a lane that is not
listed as `done` below must be re-run from its brief if the machine is lost.

| Lane | Role | Scope |
|---|---|---|
| reg-engines | control-plane-integration-engineer | wave-2 engines reachable through `control_plane.invoke`, path fields, role grants |
| reg-layers | twenty-layer-architecture-engineer | wave-2 interfaces and tests appended to the layer registry, scenarios bound |
| assurance | L20 independent assurance module (`engineering_os/assurance.py`): the reviewer is never the producer | done (`121bab9`): assign/record/verify/gate with source-bound receipts; control-plane registration in wave 2 |
| scenario-g | Release engine acceptance: spec, test on a synthetic repository, evidence | done (`347bd86`): 22 tests, never tags or pushes, evidence reproducible; registration in wave 2 |
| release-prep | github-integration-release-engineer | changelog backfill, release gate list, SDK label, release checklist |
| sec-isolation | agent-isolation-security-engineer | SEC-07, SEC-12, measured isolation evidence |
| sec-findings | enterprise-security-privacy-engineer | SEC-10, private-mode finding, behavioural audit probes |
| agents-20 | Standing policy: a team of up to twenty specialist roles for every build and upgrade, bound to `governance/agent-roles.json` | done (`823e6b5`): policy file, standalone loader, orchestrator reads its limits from it, specialist agent definition; router/skills wiring in wave 1 |
| master-docs | master-build-engine-engineer | manifest, loader and drift test for the two MASTER documents |
| motion-policy | Purposeful digital motion policy: one central policy file, validator, tests, registry build refuses a motion with no stated meaning | done (`f95b85e`): 47 purposeful, 37 legacy-unclassified pinned, 400 reference, 156 index, 0 violations |
| install | claude-code-integration-engineer | vendored pack, Scenario I test and evidence |
| ci | testing-self-healing-engineer | time limits, node tests in no workflow, positive isolation job, coverage guard |
| activation | Run the approved tools, skills and engines for real and record what ran on this host | done (`867aebf`): 5 of 6 tools ran from their locks, Headroom 71% lossless reduction, 33/33 engine calls; receipt regenerated at the final commit |

Independent reviewers (read-only, never the producer of what they review): three on the
#30 merge (authorization, isolation, merge quality) and two on the wave-2 engines
(build, upgrade, requirements; memory, healing, orchestration, reasoning).

Still to start: the port of motions from earlier branches (waits for the motion-policy
lane), the wiring pass (router, skills, prompts, `hub.py`), status documents, the final
review and the report.

Host limits that shape the run: 4 CPUs. The workflow runner allows two agents at once
on this host, so lanes run as direct background agents; each runs only its own targeted
tests, and the full suite runs once at the gate.

## What the mapping stage established

- No central team policy, MASTER manifest or motion-purpose policy exists on any branch.
- The wave-2 engines run for real through their own entry points but are not registered
  in the control plane, so those runs carry no grant, audit row or receipt.
- In GitHub CI the sandbox tier is `plain`: the sandbox, cage and wall tests are skipped
  there. Positive enforcement has been measured only on a host with user namespaces.
- `detectors.Sandbox` (SEC-07) was measured reading and writing outside its copy; only
  its environment scrub holds. `layers.verify` (SEC-12) runs tests with the caller's
  environment.
- None of the six priority tools is installed on a fresh machine; their dated receipts
  describe an earlier host.
- A release tag is created only when the owner publishes a GitHub Release whose target
  is the merge commit. Until then the truthful wording is "recorded, tag pending".

## Restart record

- 08:36Z: every lane of the first launch stopped on a model usage limit, nearly all before
  writing anything. Only the motion-policy lane left files (uncommitted, unreviewed).
- Lane briefs are kept outside Git in the session scratchpad (`briefs/lanes/<lane>.md`),
  so a relaunch does not depend on the conversation. If the machine is lost, the briefs
  are lost too: the scopes in the "Team at work" table above are the source to rewrite them.
- Relaunched with 18 agents at once: the 13 engineering lanes and the 5 independent
  reviews. Motion port and status documents start as lanes finish.
- Each lane is merged here and pushed as soon as it passes the gate; no lane waits for
  the others.

## Independent review register

Reviewer findings JSON is kept in the session scratchpad (`reviews/<key>.json`) with the
proofs of concept. Each finding is fixed by a lane that did not review it, then re-checked.

| Review | Verdict | Findings | Fixed by |
|---|---|---|---|
| pr30-authz | approve-with-fixes | F1 medium (SDK `checkout_guard` bypass via submodule config runs a planted filter during `master-release.eligibility`), F2 low (read-only memory actions create a lock or migrate), F3 low (registered-project rule depends on wording) | review-fixes; F2 journal half: sec-findings |
| pr30-merge-quality | approve-with-fixes | nothing lost or weakened by the merge; F1/F2 low (SEC-09 and SEC-11 probes do not exercise the real path), F3/F4 low (stale docs) | sec-findings, sec-isolation, reg-engines, review-fixes |
| w2-memory-heal-orch | approve-with-fixes | **H1 high** (self-healing reports "repaired" while its patch adds a new defect), 5 medium (journal has no lock; secret filter misses keys next to Arabic letters; reviewer-is-producer check ignores history; unbounded test log; zero-evidence root cause reported as supported), 7 low | w2-fixes (H1, L2, M3, M5, L6, L3, L5), sec-findings (M1), review-fixes (M2, L7), sec-isolation (M4, L1, L4) |
| pr30-isolation | approve-with-fixes | strict sandbox held against every direct escape tried (sockets, files, env, /proc, fds, setuid, Git pointer); 4 medium: lazy-fetch config runs a program during the hardened Git check (SEC-09 status was wrong), a strict child can plant a Git config that runs later on the host, workspace-run blocks peers, the upgrade path runs hostile tests unsandboxed (same cause as SEC-07); 3 low | isolation-fixes (F1-F4, F6, F7, build part of F5), sec-isolation (upgrade part of F5), sec-findings (SEC-09 probe) |
| w2-build-upgrade | **block** | injection through spec fields, CSRF, session and password storage held; **3 high**: generated app's link routes ignore ownership/delete permission (a member locked out a manager), read-only upgrade audit executes target SQL so `ATTACH` writes files anywhere, WAL-mode databases are corrupted by the upgrade; 8 medium (sub-resource read bypass, two-hop scoping, mutable principal, acceptance criteria and NFRs reported passed without being exercised, detectors touch the original target, breaking requests reported met, negated locales ignored); 4 low | build-fixes (W2-BU-*, W2-RQ-*), upgrade-fixes (W2-UP-*) |

All findings predate the security merge; none was introduced by it. The release is blocked
until the 4 high findings (H1, W2-BU-01, W2-UP-01, W2-UP-02) are fixed and re-checked by
their reviewers.

## Re-check register (independent re-checks of the fixes)

Each fix is re-checked by an agent that did not write it. Findings JSON and proofs of
concept are in the session scratchpad (`reviews/recheck-*.json`).

| Re-check | Verdict | Result |
|---|---|---|
| recheck-authz | approve-with-fixes | F1 partly (nested submodules; release engine ran a planted filter during read-only eligibility), F3 partly (origin spellings), M2 residual (Arabic labels without ':'), docs — all fixed by lane recheck-fixes |
| recheck-w2-heal | approve-with-fixes | **H1 closed** (seven attack variants rejected); low residuals in detectors keys, reasoning minimum support, Lifecycle ownership — lane heal-fixes-2 |
| recheck-isolation | approve-with-fixes | F1, F2, F6, F7 fixed (F1 held against 18 Git config cases); new medium: strict mode mounted a program's whole install folder (secret read from share/) — lane isolation-fixes-2 |
| recheck-upgrade | **block** | W2-UP-01 closed (42 SQL attack scripts refused), W2-UP-03 closed; new HIGH: a copied hot journal makes SQLite delete an arbitrary file — lane upgrade-fixes-2; W2-UP-04 residual phrasings |
| recheck-security | approve-with-fixes | SEC-07, SEC-10, M1, L1, L4, private-mode fixed (measured); SEC-12 partial (edited exception test files ran outside the sandbox), M4 partial — lane sec-fixes-2 |
| recheck-release | **block** | release-engine Git hardened, but sdk.engineering_sdk.git (checkout_guard) still runs a promisor program; new: homoglyph host matched a registered repository — lane recheck-fixes-2 |
| recheck-build | approve-with-fixes | W2-BU-01 closed; build-fixes items fixed — lane build-fixes-2 |
| recheck-heal-2 | approve-with-fixes | items a–h fixed, H1 holds; W1 (a much worse measured finding kept), NEW-1/NEW-2 report and doc text, g bare TypeError — lane heal-fixes-3, merged `48e8a40` |
| recheck-remote | approve-with-fixes | N1, N3 fixed; N2 partial: NEW-1 medium (ssh/git percent-encoded or bracketed user info gets a write scope), NEW-2 medium (empty filter driver name runs during release eligibility), NEW-3, NOTE-1 low — lane remote-fixes-2 (fix and re-check loop) |
| recheck-security-2 | **block** | the original install-folder PoC no longer leaks; still open: QA run-tests mounts the whole interpreter prefix (`adapters.py`, medium, release blocker) — lane wave2-registry; repository root shadows the standard library in the pinned runner (medium), venv interpreter reads the plain tier and strict tests run unsandboxed (medium), node in `/opt` mounts `/opt` (low), loopback whole prefix (low), deleted-open files escape the disk cap (low) — lane sec-fixes-3 (fix and re-check loop) |
| recheck-build-2 | approve-with-fixes | login throttle, PUT/PATCH checks and W2-BU-01 hold (39,487 requests, 0 mismatches); Arabic removal phrasings partly dropped (medium) and three generated-test gaps (low) — lane build-fixes-3 (fix and re-check loop) |
| recheck-upgrade-3 | running | upgrade-fixes-3 |
| review-context7 (#32) | block, then approve-with-fixes at `8b2c512` | F1, F3, F5, F6, F7 fixed by the #32 author; F2 (registry still says discovered and unreviewed while MASTER 1.2.0 tells agents to use it) and F4 (no hook limits what is sent) wait for the owner; N1–N3 low sent to the author |

## Release blockers (status at 2026-11-28 13:45Z)

| Blocker | Status |
|---|---|
| H1 self-healing reports "repaired" for a patch that adds a defect | closed, re-checked |
| W2-UP-01 read-only audit executes target SQL | closed, re-checked |
| W2-BU-01 generated app link routes ignore ownership | closed, re-checked (recheck-build-2) |
| W2-UP-02 WAL corruption → new super-journal deletion | closed, re-checked (recheck-upgrade-3); new schema-loader crash and memory findings in lane upgrade-fixes-4 |
| Release engine runs a planted program during read-only checks | fixed for promisor and nested submodules; empty filter driver name in lane remote-fixes-2 |
| Strict mode mounts whole install folders (secret readable) | QA run-tests path fixed (`d988aaa`, merged `e5d8d35`, held in review); venv and root-shadow paths in lane sec-fixes-3 |
| Generated suites run outside the sandbox (SEC-16) | Python suite sandboxed (merged `c4e22ad`); browser suite refused by default, host run only by explicit recorded opt-in; shared-copy medium in lane f5-fixes-2; sandboxed browser run is an owner decision (governor memory ceiling) |
| Context7 (#32) | owner approval recorded by the #32 session (confirm with the owner); guard and surface re-checked, third re-check running |

## CI milestone

- 2026-11-28 10:18Z: the isolation job "Full sandbox tier with no skipped isolation test"
  passed on a GitHub-hosted runner at `6a0330a` (run 46134437218) — the first positive
  isolation proof in CI. It is release-gating since wave2-install (`e98c07d`, merged `d1d7e43`).
- 2026-11-28 12:40Z: full local suite green at `5e6fc42`: 2256 ran, 0 failures, 0 errors,
  9 skips, 15 expected failures (949 s). Layer verify (at `596f8b8`): 16 VERIFIED; L16
  INCOMPLETE (the browser test skips inside the strict layer sandbox since install folders are no
  longer mounted whole); L03, L09, L19 not yet run (frozen swarm tests need a quiet host).

## Merged since the stage-2 launch (lane → merge commit)

sec-isolation `bd0dbbb`, sec-findings `2fdbd4c`, isolation-fixes `2541de2`/`af0e83a`, wiring-1
`8800176`, status-docs `2c0667f`, motion-port `41bf3d9`, upgrade-fixes `1e5e20d`, build-fixes
`fb668d1`, recheck-fixes `dc69949`, heal-fixes-2 `1b0f09f`, sec-fixes-2 `1c441e3`, build-fixes-2
`990a951`, remote-fixes `2e6dd11`, upgrade-fixes-3 `8dd4fb6`, wave2-install `d1d7e43`,
concurrency-20 `d45999a`, heal-fixes-3 `48e8a40`, sec-cleanup `5a2d957`, PR #34 `1cba4d1`,
f5-build-sandbox `c4e22ad`, PR #35 `9cdf90b`, wave2-registry `e5d8d35` (seams to `7bd0667`),
install-fixes-2 `3f32717` (re-pin `73fd0b5`), team-fixes `2699904`. In
flight: remote-fixes-2, sec-fixes-3, build-fixes-3, upgrade-fixes-4, install-fixes-2, team-fixes,
f5-fixes-2; reviews of PR #32 (third re-check) and PR #37 (Codex delivery that replaces #33, which is
not merged); then a seams lane for the queued requests (wording "waves no larger than effective", L03
binding of the agent-team tests, role owned paths, CHANGELOG, LAYERS.md wording, route read:repo).

## Acceptance scenarios

Verified by running each test file alone on `0986919`.

| Scenario | Subject | State | Test |
|---|---|---|---|
| A | Master build | Passing | `tests/test_build_engine_e2e.py` (4), `tests/test_build_engine.py` (31) |
| B | Master upgrade | Passing | `tests/test_upgrade_engine.py` (45) |
| C | Video pipeline | Passing, 1 skip (sample media is kept outside Git) | `tests/test_video_pipeline.py` |
| D | Memory resume | Passing | `tests/test_memory_unified.py` (25) |
| E | Security governor | Passing | `tests/test_governor.py` (49) |
| F | Self-healing | Passing | `tests/test_self_healing_loop.py` (20) |
| G | Release engine | **Partial**: read-only pieces only, no acceptance test, spec or evidence | — |
| H | Adaptive orchestration | Passing, 1 skip (live metrics file is outside the repository) | `tests/test_orchestrator.py` (38) |
| I | Permanent Claude Code install | **Partial**: bootstrap mechanics pass, no acceptance test or proof at this head | `tests/test_gaie_factory.py` (20) |

The registry reports 20 of 20 layers `VERIFIED`, but it runs 35 of 99 test files and binds
no scenario. That figure is not yet a statement about scenarios A–I.

## Open items

Status values: `open`, `in progress`, `done` (with the commit).

| Id | Item | Status |
|---|---|---|
| pr30 | Review and merge the security hardening of #30 | merged into this branch (`ff3368e`); independent review in progress |
| motion-policy | Purposeful digital motion policy: one central policy file, validator, tests, registry build refuses a motion with no stated meaning | done (`f95b85e`) |
| motion-port | Bring over motions that exist only on earlier branches (`claude/native-motion-engines-wip`, `feat/chromium-motion-stack`), as they are, each with a stated meaning and a fresh browser proof | done (`41bf3d9`): 60 motions ported with meanings and a Chromium receipt; counted by the policy (`ported-sdk`, purposeful 107) in `c31e0c0` |
| agents-20 | Standing policy: a team of up to twenty specialist roles for every build and upgrade, bound to `governance/agent-roles.json` | done (`823e6b5`): policy file, standalone loader, orchestrator reads its limits from it, specialist agent definition; router agent-team block merged with wiring-1 (`8800176`); policy 2.0.0 admits agents by work class with load, memory and quota gates and every build/upgrade plan and report carries the team record (concurrency-20, `d45999a`). Not enforced by a hook: live spawn count, honest work class, quota back-off |
| master-central | `MASTER_BUILD` and `MASTER_UPGRADE` adopted, one canonical source with version and digest, drift test | done (`157d8d1`; pinned 1.1.0 in `daacfa6`, merged with wiring-1 in `8800176`) |
| registry | Register the wave-2 engines in `governance/engines.json` and `engineering_os/adapters.py`; append their interfaces and tests to `governance/layers.json`; bind scenarios A–I | partly done: reg-engines (`9a8903c`), reg-layers (`47848b5`), fix-lane tests bound (`264fbd8`); wave-2 wiring pending |
| assurance | L20 independent assurance module (`engineering_os/assurance.py`): the reviewer is never the producer | done (`121bab9`): assign/record/verify/gate with source-bound receipts; control-plane registration pending (wave 2) |
| scenario-g | Release engine acceptance: spec, test on a synthetic repository, evidence | done (`347bd86`): 22 tests, never tags or pushes, evidence reproducible; registration in wave 2 |
| scenario-i | Install proof in a new Claude Code session and in an independent project | done for the steps without a model (`5189d2a`; evidence re-recorded after each later merge, last in `ec76969`); the fresh Claude Code session is pending the owner (model-backed, billed) |
| security | Remaining findings in `docs/evidence/gaie-20-layers/security-findings.json`; measured isolation | partly done: sec-isolation (`bd0dbbb`), sec-findings (`2fdbd4c`), isolation-fixes (`2541de2`) merged; findings regenerated in `d9c84ef` (open 2: SEC-16, SEC-17, low); release blockers listed above |
| activation | Run the approved tools, skills and engines for real and record what ran on this host | done (`867aebf`): 5 of 6 tools ran from their locks, Headroom 71% lossless reduction, 33/33 engine calls; receipt regenerated at the final commit |
| status-docs | `docs/OPERATING_SYSTEM_STATUS.md`, `CHANGELOG.md`, `docs/GAIE_FACTORY.md` are stale | done (`2c0667f`): status documents, README and the final report skeleton; a final pass at the release head remains |
| review | Independent engineering review of the whole branch | open |
| release-prep | Release provenance job list, SDK 1.0.1 label, changelog backfill, post-merge checklist | done (`8d29263`) |
| release | Version, changelog and release record; merge to `main` | open |
| report | Final report in Arabic and English with a scenario matrix checked by a test | open |

## How to pick up

```
git fetch origin claude/eager-feynman-kztjo4 && git checkout claude/eager-feynman-kztjo4
export GAIE_HOME=/tmp/gaie-home          # private state, never inside Git
export TMPDIR=/tmp                       # tests bind AF_UNIX sockets; long paths fail
python3 -m unittest discover -s tests    # the CI gate
python3 hub.py audit
python3 scripts/security_scan.py scan
python3 hub.py layers --verify           # writes receipts under $GAIE_HOME/layers
```

Receipts, memory checkpoints and ledgers are private state outside Git. They are not on a
fresh machine; run `hub.py layers --verify` again in each new environment.

## Boundaries that hold for this work

- The swarm stack is frozen: everything under `swarm/`, `.claude/agents/swarm-*.md`,
  `.claude/settings.json` and `tests/test_p3_*.py` (162 files, `swarm/phase3/FREEZE.json`).
  Do not edit, re-run or re-freeze it. The 1,000-agent experiment is cited, not repeated.
- `governance/layers.json` changes only additively.
- No deploys, no paid services, no skipped or weakened checks.
- A host limitation is recorded as a limitation, never as a pass.
