# GAIE OS — handover at the owner's safe shutdown (2026-11-28 14:15Z)

The owner stopped this session and every task it started. Nothing was merged after the stop, no
test was started after it, and no file was deleted. This page lets a new Claude Code session
continue exactly from here. `RESUME.md` (same folder) keeps the history; this page is the state.

## 1. Where things are

| Item | Value |
|---|---|
| Final integration branch | `claude/eager-feynman-kztjo4` (PR #31, draft); head before this page: `2699904` |
| Last fully green CI | `78cdf84`: all 7 workflows passed (verify, operating-system, Governor isolation, Security audit, Dependency audit, Motion cross-browser, Next generation intelligence). `2699904` was not yet observed green at the stop |
| Last full local suite | `5e6fc42`: 2256 ran, 0 failures, 0 errors (9 skips, 15 expected failures) |
| `main` | untouched; nothing merged to `main` |
| Release | none cut; version not chosen (owner decision) |

## 2. Pull requests

| PR | Head | State | Next step |
|---|---|---|---|
| #31 | `2699904`+this page | draft, integration branch | merge the lanes below, final evidence, owner decisions, then merge to `main` |
| #32 Context7 | `a58a106` (reported by the #32 session after the stop) | owned by Claude Code only (owner decision relayed by the #32 session and by an owner-account comment on #31; ask the owner for a yes/no confirmation of F2/F4 before `main`) | re-check the whole delta `3188715..a58a106` (re-check 4 of `..fc2dc95` was stopped unfinished). After the stop the #32 session added `eb66f56`: the root `.mcp.json` is moved to `integrations/context7/mcp.json` and served only by the gaie plugin (`.claude-plugin/plugin.json` `mcpServers`); a fourth egress hook (`Bash|WebFetch|mcp__.*`, `guard.py --egress`); MASTER sections reworded and re-pinned to 1.2.1; `tests/test_gaie_factory.py` `test_plugin_manifests_stay_inside_the_repository` narrowed to allow exactly that `mcpServers` value (check this: it is the install lane's test); and `a58a106` adds fresh-container host-session evidence. Then merge through the gate (expected conflict `scenario-i.json`, re-record; also re-check the MASTER pins against team-seams' planned re-pin) and send the merge SHA to the #32 session, which needs it for the Codex unlock conditions in `component-ownership.json` |
| #33 Codex (historical) | `2e992d5` | frozen, superseded by #37 | do NOT merge |
| #34 SQLite fixture | `26c502a` | merged into #31 (`1cba4d1`) | done |
| #35 governor-bin fixture | `6e9dde1` | merged into #31 (`9cdf90b`) | done |
| #37 Codex delivery | `645ac89` (reported after the stop; the review was of `268bbb5`) | review of `268bbb5`: not mergeable (GOV-1 high, INT-2 medium, posted on #37). Codex reports `645ac89` passes the seven standard workflows; its only red job is the ownership gate on a base without checker and policy | re-check the delta `268bbb5..645ac89` (Codex reports that `645ac89` uses `pull_request` at line 5 of the workflow, not `pull_request_target`; verify) |
| #38 Codex governance bootstrap | `028080c` (+ one-file workflow install `fbb4a4b`, same workflow bytes as #37) | requested after the stop, in a #31 comment from the owner account: adopt the trusted-base checker and policy into #31, then install the protected workflow, and record the resulting #31 SHA so Codex can sync #37 | NOT done (the session was stopped; Codex asks for it once the owner authorizes this narrow step): independently review `028080c` (no workflow; seven checks passed per Codex) and `fbb4a4b` (workflow with `pull_request` at line 5, per Codex; verify against the repository's trigger guards), merge through the gate, then post the resulting #31 SHA on #31 |

Context7 stays exclusive to Claude Code; Codex works independently on #37. Do not edit Codex
branches; review them and merge them through the #31 gate.

## 3. Lane branches (pushed at the stop, unmerged, base in brackets)

| Lane | Branch head | Contents | State | Next step |
|---|---|---|---|---|
| remote-fixes-2 | `gaie/r-remote-fixes-2` `d6f3db4` (2e6dd11) | recheck-remote NEW-1..3, NOTE-1 and round-2 UR-1..5, C1 (10 commits) | fixed through round 2; final re-check not recorded | one independent re-check, then gate |
| sec-fixes-3 | `gaie/r-sec-fixes-3` `744eee8` (sec-cleanup 5c2885f) | recheck-security-2 items 1-7, round-2 F1, F5, L1, L3; last commit is a WIP checkpoint (governor disk cap, isolation.json, SECURITY_GOVERNOR.md, test) | round 2 in progress | finish the WIP commit's work, re-check, gate; then the deferred governor items F5E-1 (AF_VSOCK in loopback) and F5E-3 (disk cap: unlinked files, chmod-000 dirs) |
| build-fixes-3 | `gaie/r-build-fixes-3` `9a2fa81` (d45999a) | recheck-build-2 W2-RQ-01 phrasings, lockout/link/scope generated tests (4 commits) | round 1 done; re-check not recorded | re-check (phrasing + mutation lenses), gate |
| upgrade-fixes-4 | `gaie/r-upgrade-fixes-4` `a9156be` (b6395c1) | recheck-upgrade-3 N1-N4, item 2 (5 commits) + WIP checkpoint (detectors loader, UPGRADE_ENGINE.md, loader test) | round 1 in progress | finish the WIP, keep PR #34's portable fixture, re-check, gate |
| f5-fixes-2 | `gaie/r-f5-fixes-2` `6e6caee` (714a93d) | review-f5 F5E-2, F5C-1..3 (6 commits) | re-check: approve-with-fixes | round 2: R2-1 medium (suite copies under world-writable /tmp: a planted /tmp/node_modules/playwright runs on the host browser opt-in; use a trusted 0700 run base, refuse otherwise), R2-2 medium (update tests/test_sec_cleanup_build_suites.py to the failed/not-isolated contract), R2-3 low (evidence_kind uses `executed`); bind the four test_f5_fixes_2_* files to L16 |

Not started (no commits; worktrees were at `2699904`):

- **scan-hardening**:
  - N2 medium: `scripts/security_scan.py` misses AWS_SECRET_ACCESS_KEY, SECRET_KEY, JWT_SECRET, a non-ghp GITHUB_TOKEN, x-api-key, camelCase apiKey/clientSecret/accessToken, driver-suffixed DB URLs, redis://:pw@, and glpat-/npm_/whsec_/sbp_/ya29 values.
  - Low: N1 (the 64-character bound), N3 (JWT rule quadratic), N4 (memory URL rule: empty user, quadratic), F3-rest (RecursionError in `hub.py register`), N6 (register FIFO hang), N7 (bootstrap deep JSON, directory record).
  - Docs: `--allow-empty` and the "preserved: not a regular file" state.
- **team-seams**:
  - RT-1 `_bare_runner`, RT-2 the runner-limit resume bound, RT-3 the checker crashes.
  - The concurrency-20 requests: the AGENTS.md / router skill / MASTER prompts wording plus `master_docs pin`, the L03 binding, role owned paths with the scenario-h digest, and the CHANGELOG.
- **registry-lows**:
  - AUTHZ-2: build the release review gate from assurance receipts.
  - Refuse a self-approving or path-owning assurance reviewer, and state that receipts are `authenticated:false`.
  - The LAYERS.md sentence about L06/L16.
  - `read:repo` in the 1.4.0 build intent.
- **final seams**: the motion preview BT.709 flags reported by Codex; the status-docs purposeful count (47 to 107); the final `activation.json` regeneration; `hub.py layers --verify` for all 20 layers on a quiet host (L03, L09 and L19 never ran; L16 is incomplete until the browser decision).

## 4. Release blockers and open security items

- No critical or high finding is open on the integration branch. The security findings register reads open 1 (SEC-17, low, reserved video pipeline).
- Fixed in lanes, not merged yet: the empty filter driver name (remote-fixes-2) and the venv tier / root-shadow paths (sec-fixes-3).
- Medium items still open:
  - f5-fixes-2 R2-1 and R2-2;
  - the scanner credential shapes (scan-hardening N2);
  - #32 re-check 4, not finished;
  - #37 GOV-1 (high) and INT-2 (medium) at `268bbb5`. Codex reports both are addressed at `645ac89`; this is not yet re-checked.

## 5. Owner decisions waiting

1. Release version: 0.2.0 or 1.0.0.
2. Confirm yes/no the Context7 decisions F2 (approve with an exception for an unpinnable remote service) and F4 (outbound guard hook, active only where the gaie plugin is installed; this repository's own sessions are not guarded, because `.claude/settings.json` is frozen).
3. The browser suite inside the sandbox: raise the governor `memory_mb` ceiling from 65536 to 131072, or add a browser profile. Chromium needs more than 80 GiB of address space. Until then the browser suite is refused by default and runs on the host only by an explicit, recorded opt-in. L16 and scenarios A and C depend on this.
4. SEC-17: release the reserved `engineering_os/video_pipeline.py`, or have its owner session fix it.
5. #37/#38: authorize the narrow governance bootstrap (#38 `028080c` plus the one-file workflow `fbb4a4b`) on the integration branch. Codex reports the workflow now uses `pull_request`, so no exception to the trigger policy is requested; the review must confirm this.
6. Legacy motions: 37 legacy and 65 not ported.
7. CODEOWNERS and branch protection (#37 touches CODEOWNERS).
8. The #32 session changed this cloud environment's setup script to install the gaie plugin in new containers.
9. One model-backed fresh-session Scenario I run (plan quota, no added cost).

## 6. How to resume (new Claude Code session)

1. Read this page, then `RESUME.md`. Do not reread history and do not redo merged lanes or finished reviews.
2. `git fetch origin claude/eager-feynman-kztjo4 gaie/r-remote-fixes-2 gaie/r-sec-fixes-3 gaie/r-build-fixes-3 gaie/r-upgrade-fixes-4 gaie/r-f5-fixes-2 claude/zealous-euler-ctmxtf`
3. Make one worktree per lane outside the repository, using local branches named `gaie/r-<lane>`. Merge each lane into a separate gate worktree (detached at the integration head) with `git merge --no-ff`. Then run:
   - `python3 scripts/security_scan.py scan` (findings must be `[]`);
   - `python3 hub.py audit`;
   - each changed `tests/test_*.py` alone, plus `test_layers`, `test_contracts`, `test_layer_scenarios`, `test_isolation_enforcement` and `test_sec_fixes_2_layers`.

   Regenerate derived evidence only with its own command:
   - `python3 tests/test_gaie_install_scenario_i.py record`;
   - `python3 tests/fixtures/release/scenario_g.py --out docs/evidence/gaie-20-layers/scenario-g.json`;
   - `python3 scripts/isolation_evidence.py --out docs/evidence/gaie-20-layers/isolation.json`;
   - `python3 scripts/gaie_bootstrap.py install --scope project --target . --apply` for the `.claude` mirrors (restore them from the first parent before regenerating).

   After the merge commit passes, `git push origin HEAD:claude/eager-feynman-kztjo4`.

   Every change to a `PROCESS_ONLY_TESTS` file in `engineering_os/layers.py` needs an independent review of its diff and a re-pin of that one entry in its own commit. New test files need a binding in `governance/layers.json` and `LAYERS.md`.
4. Each fix lane is implemented by one agent and re-checked by a different agent (reviewers never review their own work). A medium-or-higher finding is confirmed by a second, skeptical agent before it counts.
5. Keep agent waves within host capacity: load below about 6 on 4 CPUs. The binding limit is the subscription quota, not the CPU.
6. Release only when all of these hold:
   - CI is green on the exact final commit;
   - no critical or high finding is open;
   - scenarios A–I are verified;
   - the owner's decisions above are made.

   Then merge PR #31 into `main` with a merge commit. The owner publishes the GitHub Release `engineering-os-vX.Y.Z` on that merge commit.

Session-local material (lane briefs, review JSON files, proofs of concept, gate logs) was kept in
the stopped session's scratchpad. It is lost when that container is reclaimed. Every finding
needed to continue is summarised above.

## 7. Independent Codex delivery checkpoint

The preceding entries preserve the Claude Code shutdown checkpoint. This update
records the later verification of the independent delivery through #37.

- #37 `645ac89` passed all seven standard workflows. Both Python jobs ran 2,443
  cases without unexpected failures. The replacement ownership workflow uses
  `pull_request`. Its separate check refused attestation on a base without the
  checker or pinned policy. The two hardened Git calls passed the audit against
  the existing evidence.
- #38 at `028080c` passed all seven workflows and is ready for the authorized
  bootstrap review. The separately reviewed workflow artifact `fbb4a4b` is one
  file. The integration owner installs it on the trusted receiving branch, then
  #37 incorporates that base before the ownership check attests the delivery.
  The first installation on `main` also needs an approved trusted base.
- The `2699904` rehearsal at `a2e10bd` refreshed the two Codex build and upgrade
  projections after the canonical skill changes. All 51 Codex tests including
  native SDK acceptance and all 11 independent live security checks passed.
  The subsequent shutdown checkpoint changes only these two handover documents.
- Registry health resolves 24 engines, 127 governed actions and all 20 layer
  contracts. The closure checks are separate from final layer execution.
- Retain the separate owner decisions and lane gates above. The #37 evidence and
  local runtime limits are in `docs/evidence/gaie-20-layers/v10-recovery.json` on
  the `codex/gaie-v10-handoff` branch.
