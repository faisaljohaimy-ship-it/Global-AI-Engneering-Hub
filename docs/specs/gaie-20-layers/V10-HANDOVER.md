# V10 integration handover

The V10 integration candidate is developed on `codex/gaie-v10-integration` and
is based on #31 at `1cba4d101477c8eaf86fbce7afd43c78d446d96f`. At intake,
`main` was `65c84fe784489f0b6dd77eaabbe11afd4bfaf13d`. #31 carries the
#24 and #27 heads, the resolved changes from #30, and the merged #34 SQLite
test repair. The swarm experiment remains frozen. Keep #31 as the final path
and compare its current head again before merging a candidate into it.

## Stage 1 — coordination, context and verification fixtures

Six native Codex subagents covered architecture, orchestration, native runtime
and registry, linked-project SDK, Vercel, and independent quality review. The
coordinator isolated edits by branch and file scope. Lease checks now evaluate
expiry after acquiring the store lock. Lifecycle retries atomically reuse a
matching task and reject a task ID bound to a different specification or project.
The branch remains held until explicit recovery because a lease fences store
writes while the actual worker can still be running. The standalone orchestration
run passed 93 tests and skipped one historical experiment check. Eleven WAL
and snapshot checks passed in an isolated rerun. The governor fixture now uses
an interpreter baseline so its mount assertion works on hosted Python. The
candidate adopts #35's independently reviewed assertion when reconciling the
two versions of the fixture.

Python AST symbol retrieval checks source freshness once per selected file per
request. The memory suite passed 27 tests. A local Python 3.12.14 benchmark used
20 synthetic modules with 50 matching functions and roughly 160 KiB of comment
padding each. For `retrieve` with `limit=10` and source freshness enabled, nine
timed repetitions per revision produced medians of 221.779 ms at `1cba4d1` and
12.699 ms at `53cb60f`. Source reads went from 1,000 to 1. The SHA-256 of the
sorted-key JSON response was identical, `93b68ebdb96a6558397c722e76da0e375a5f0318d5ec1999101322820d0ddffc`.
This measures a broad symbol query and leaves lexical ranking and freshness
labels intact.

Headroom 0.45.0 ran locally using the reviewed hash-locked Python closure.
All 31 focused integration tests passed. The existing `hr` measurement harness
measured two synthetic outputs: a 160-row JSON rendering report and a 500-line
test log with one failing case. The bundled legacy Claude tokenizer counted
12,004 raw tokens and 2,237 prepared tokens (81.4% fewer in these views).
The two transformations took 0.628 s and 1.272 s. The JSON view passed the
lossless check. Both originals were retrieved by checksum and both marked
failure lines were preserved. Current-model usage and billing were unmeasured.

## Stage 2 — Context7 and native Codex composition

The candidate carries #32 and #33 through their original ancestry with
additional review fixes. #32's Scenario I conflict concerned generated evidence.
Draft [#36](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/36)
targets the integration branch and keeps the release path through #31.
The candidate first picked up #31's build sandbox fixes and merged #35 at
`9cdf90b773576771cbca24c7061c905f492811be`. The next refresh at
`e5d8d35b95289584204d7fdafc391656649ed8b4` picked up the wave-2 registry lane,
preserved the expanded L05 evidence boundary, and regenerated Scenario I
against the updated routing policy.
The `7bd0667998c13f462473f808ae78f50382671637` refresh added the canonical
`publish` route gate. Scenario I was regenerated again from the new route.
The `73fd0b51880e5faf92715379ee7f5f2ebd7bba55` refresh adds the reviewed
bootstrap and secret-handling fixes. Source freshness still uses the bounded
retrieval path. Recheck #31's current head immediately before integration.
Regenerate that receipt with `python3 tests/test_gaie_install_scenario_i.py record`
after all source commits, and verify the committed receipt with the Scenario I
suite. The shared MASTER prompts both validate at 1.2.1.

Context7 stays discovered and disabled with F2 and F4 pending. The Claude and
Codex examples stay opt-in. A hosted run requires reviewed decisions and an
independent egress review. Use the local deterministic tests for the guard and
installer. Preserve the offline default and keep private sources and credentials
out of the public receipt.

The Codex lane added native discovery wrappers and reviewed installer and
checkpoint changes. A synthetic offline Codex discovery check verified six
skill wrappers, two role declarations, and the shared instructions. Actual
role isolation depends on the parent runtime. The pinned Claude Code 2.1.332
CLI was obtained separately in a disposable directory, and its project-scope
plugin inventory exposed 22 skills, two agents and zero MCP servers. The
Scenario I judge checks agent membership independently of display order. Use
the regenerated receipt to verify the native CLI checks. The fresh model-backed
session and actual role isolation remain release checks.

## Project and release gates

Five accessible spokes had existing discovery linkage and matching pinned skill
bytes. Three project PR heads were independently exercised offline for SDK
verification and guarded MCP; their operational inventories stay private. A
ready preview can validate its build. Each Vercel project still needs a confirmed
source, root, and product identity before promotion. No Vercel settings were
changed during intake.

At intake, GitHub reported `main` protection off with no rulesets, and the
integration received HTTP 403 from the branch protection endpoint. A repository
administrator must enforce the release checklist jobs and review requirements
before promotion. Recheck the exact candidate head and the selected merge ref.
Run the published release eligibility workflow with verified CI, independent
review, and the owner's release authorization before publishing a release tag.

While the change is under review, leave the live release branch intact and use
the existing approved project pins. If a future integration reaches `main` and
must be reverted, use a reviewed revert of that integration merge, rerun all
release gates, and roll back each affected spoke's pin separately. The latest
published rollback reference at intake was `engineering-os-v0.1.4`
(`a0dca9a969a8e8a65a2ad58768ada645cc0dbd65`). Product deployment rollback stays
in the corresponding project and must preserve its data and domains.
