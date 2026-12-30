# Changelog

## Engineering OS 0.2.10 - 2026-12-28

F1 recognizes sessions opened directly above the pinned, registered Hub.
Startup and resume keep their distinct guidance. Only explicitly named Hub
audits can route from this location. The Codex plugin stays at 1.1.0.

## Engineering OS 0.2.9 - 2026-12-15

F1 marks a SessionStart with `F1 startup.` only when the host reports
`startup` explicitly. Missing or unrecognized sources keep the previous
generic guidance. The compact resume reminder is unchanged.

The marker describes the event source. Verify delivery and execution in
each host session separately. The Codex plugin stays at 1.1.0.

## Engineering OS 0.2.8 - 2026-12-15

F1 now supplies shorter guidance on resume. The Codex plugin moves to 1.1.0
and supports advisory routing on Windows without requiring POSIX file locks.
Windows routing does not enable hooks or change a user's trust settings.

Private project registrations accept canonical Unicode folder names, including
Arabic names. Existing checks on project boundaries still apply.

The governor now handles WSL2 system directories with locked submounts when
the host can enforce the required isolation. Layer L09 includes seven regression
tests for this behavior. Verify each host separately before relying on its tier.

This release covers the Hub source. It does not certify automatic hook delivery
in every mobile, desktop or cloud session.

## Engineering OS 0.2.7 - 2026-12-12

Ships four pinned, project-scoped Superpowers skills for trusted F1 checkouts in
Claude Code. F1 selects at most one relevant skill after routing; it does not
install account-wide plugins, launch duplicate agents, or change permissions.
A native Claude Code Desktop test verified the selection and invocation path.
A clean checkout verified that project skill files ship with the release.
iPhone-started sessions and Codex runtime are not part of the runtime evidence.

Adds ten F1 motion states with reduced-motion and hidden-tab safeguards.
Extended tool catalog entries are discovery records, not installed tools.
No Supabase integration or paid service is enabled.

## Engineering OS 0.2.6 — 2026-12-11

Adds a deterministic, offline F1 cost profile for engineering work in Claude
Code and Codex. It recommends context handling from small, non-sensitive
metadata; it does not call a provider, authorize tool execution, or change
account routing. Protected work keeps the original context and blocks external
dispatch, provider caching, and telemetry recommendations.

Binds the cost-profile regression tests to layer L19 and renews the
source-bound Scenario I evidence. Native automatic activation and real billing
savings remain separate verification steps.

## Engineering OS0.2.5 — 2026-12-07

Adds per-checkout F1 installation and automatic routing for Claude Code through
#86. The installer validates the reviewed hook files before enabling the mode.
The installed-session probe checks its receipt against the expected schema.
The release includes source-bound local CLI evidence for Arabic and English routing
and a pre-install control session. The [Cloud receipt](docs/evidence/f1-claude-cloud.json)
records one bootstrap and an Arabic skill read. Direct Cloud hook delivery and
English and control-session Cloud coverage remain unverified.

## Engineering OS0.2.4 — 2026-12-07

Integrates the F1 capability qualification waves from #85 into `main`: locally
qualified, bilingual skill and tool pairs for offline engineering checks, each with a
pinned reviewed tool, a probe under `scripts/` and a source-bound receipt under
`docs/evidence/`. The capability index contains 174 skills and 257 tools. These
inventory totals cover entries at every qualification stage. The fixture receipts
record what passed on their respective test hosts.

Adds a root `vercel.json` that turns off automatic Git deployments for the `main`
branch only (`git.deploymentEnabled.main: false`); feature-branch previews keep
deploying. After the merge commit no Vercel deployment record was created for either
Git-connected project. A manual redeploy or deploy hook is outside this switch.

Re-records the Scenario A source pin for the changed engineering tree. The
process-only exception list, sandbox policy, fixtures and scenarios are unchanged.

## Engineering OS0.2.3 — 2026-12-06

Adds the F1 persistent runtime (`engineering_os/runtime.py`): a durable SQLite task
queue with fenced leases, heartbeats, a watchdog, checkpoints, a per-kind circuit
breaker, named locks, and a supervisor that restarts workers and fails over to a
standby on the same host. Its status reports measured uptime, latency percentiles
and recovery time, and reports an unmeasured value as absent. See the
[runtime specification](docs/specs/gaie-20-layers/RUNTIME.md) for the guarantees,
the limits and the deployment files. No always-on host is provisioned by this change.

Its heartbeat is capped by a per-task run limit, enforced on every checkpoint and
completion, and the supervisor's restart delay is bounded for any restart count.
Leasing reads one task, not the backlog.

Makes the generated-application HTML check independent of the Python release:
the ambiguous openers `<!-->`, `<!--->` and `<![` are matched on the source text,
because `html.parser` in Python 3.13 no longer reports them as malformed and one
of them passed the check there.

## Engineering OS0.2.2 — 2026-12-04

Extends F1 with focused, bilingual selection of locally qualified developer tools
for contracts, OpenAI workflows, browser quality, performance, and static code
review. The first-turn selector reuses one policy read per request and passes
forward only the selected skill and tool identifiers. The capability index binds
observations to their local probe sources and reviewed runtime inputs.

## Engineering OS0.2.1 — 2026-12-01

Adds deterministic accounting for all 23 reviewed engineering skills on every
route, with selection by intent, focus and scope, and explicit blockers for
missing selected instructions. Portable Claude/Codex installations carry the
discovery catalog and policy, preserve unrelated user skills, and report deferred
Hub, SDK and media dependencies. Corrects three managed-install hashes so repaired
skill projections remain eligible for later installer updates. Source-bound
Scenario I records retain native fresh-session verification as pending. The
browser workflow also requires its Firefox suite to succeed.

Recovers the essential fixes from PR55 on the current source: managed capability
registration stages writes and checks concurrent edits before publishing its
manifest; build publication protects existing outputs; layer acceptance binds
individual scenario results while retaining method and subtest-event accounting.
Release verification binds repository, workflow attempt, independent review and
the actual merged pull request. Local media inputs use an explicit file/pipe
protocol allowlist. SDK1.1.0 adds integrity-checked installed-capability discovery.
See the [reconciliation scope](docs/specs/operating-system/pr55-reconciliation.md)
for the preserved boundaries and deferred work.

Hardens OpenRouter completion validation: partial or failed completions are rejected
without replaying the request or selecting another provider. Replaces the generated
application's case-sensitive HTML checks with parsed tag and attribute validation,
including active attributes, embedded documents and remote resource references.
Aligns the merge-policy checker with the actual `Preview – gaie-hub-preview`
environment while retaining the existing required checks and protections.

Preserves the Hub preview builder's refusal to overwrite an existing output path
and its explicit, source-bound public asset manifest. Corrects the README's stale
statements about factory files and scenario bindings. The SDK and product repositories keep
their independent versions and deployment identities. Product source cutover and
native agent-host execution require their own evidence; this version entry does
not attest to either. Release eligibility remains tied to the exact reviewed
commit and successful required CI jobs.

## Engineering OS0.2.0 — 2026-11-28

Adds the GAIE software factory: a deterministic Arabic/English master router
(`hub.py route`), master build and upgrade prompts, six `gaie-*` skills, a
read-only verifier agent, private per-project engineering memory, read-only project
inventory with a coverage matrix (`hub.py inventory`), public project aliases with
a private overlay, the `gaie-factory` registration pack, an idempotent Claude Code
bootstrap and a plugin manifest. Existing motion sources are unchanged; motion
files are only added. Changed existing interfaces include: `hub.py architecture`
output comes from engineering_os/layers.py; `hub.py health` and SDK `verify` read
project files only as single-link regular files; SDK `target` runs Git with the
checkout's fsmonitor and hooks off and inherited GIT_* ignored, and refuses a
checkout with filter programs or hidden index entries. The SDK bytes differ from
engineering-sdk-v1.0.0, so its label moves to 1.0.1 (sdk/VERSION and the
engineering-sdk pack); it ships in this OS release with no engineering-sdk tag.
No product was modified, no repository created and nothing deployed; host
evidence is limited to skill discovery and invocation in clean sessions. See
docs/GAIE_FACTORY.md and docs/evidence/2026-11-28-gaie-factory.md.

## Engineering OS0.1.4 — 2026-11-28

Adds `python3 scripts/verify_operational_capabilities.py`: five fixed local fixtures
for callable surfaces (Engineering SDK stdio MCP and file verification, a task
handover reclaimed through a reopened TaskStore, a blocked model-router decision
without project evidence, Motion SDK sampling with reduced motion and SVG export,
literal UTF-8 search with Ripgrep). It accepts only capability IDs from a fixed list
and prints JSON with wall time and source digests; verify.yml runs the first four.
Evidence: docs/evidence/2026-11-28-operational-capability-validation.json. Files and
one CI step are added, nothing is removed; SDK1.0.0, packs and motion sources are
unchanged from OS0.1.3. Tag at a0dca9a969a8e8a65a2ad58768ada645cc0dbd65.

## Engineering OS0.1.3 — 2026-11-28

Moves the three isolated browser/quality locks (motion-library/chromium-stack, verify
and quality) from Playwright 1.63.0 to 1.65.1. catalog/capabilities/playwright.json
pins the version, upstream revision and npm integrities, and the workflows read the
version from it. A native Chromium runtime claim requires the approved receipt SHA256,
hashed and parsed from the same bytes (engineering_os/control.py); the CI native smoke
frame budget drops from 100 to 20 ms. Adds seven dated evidence files
docs/evidence/playwright-1.65.1-*.json and tests for missing or malformed digests,
changed receipt bytes, expired proof and receipt replacement during reading. SDK1.0.0
and packs are unchanged from OS0.1.2; historical 1.63.0 evidence keeps its dates.
Tag at 6d6501566b61ea9a01137c93c2811c9c10522943.

## Engineering OS0.1.2 — 2026-11-28

Adds optional local Headroom 0.45.0 context preparation: tools/headroom_context.py,
a bounded worker (tools/headroom_worker.py) that denies IP sockets, the
headroom-context-engineering skill, the headroom-context pack 0.1.0 and a hash-locked
68-package closure in integrations/headroom/requirements.lock. Originals are kept with
their SHA256 for exact retrieval; protected, short and code inputs pass through.
verify.yml installs the lock and runs tests/test_headroom*.py; Dependabot checks
integrations/headroom weekly and only opens pull requests. sdk/capabilities.json
gains a headroom-context entry; sdk_version stays 1.0.0 and sdk/engineering_sdk.py
is unchanged. No provider call, native host interception or product runtime
dependency.
Tag at 81b2374aaf8aa7c04d38ed122a9b92e12afc483e.

## Engineering OS0.1.1 — 2026-11-27

Extends reviewed dependency proposals to all three isolated browser/quality
lockfiles and adds bounded weekly/manual advisory audits. Shared driver proposals
stay grouped; no installation or merge is automatic. SDK1.0.0 and all motion/runtime
source bytes remain unchanged from OS0.1.0, so existing approved product pins remain
supported without a forced update.
Release validation follows later scheduled/manual advisory failures as well as
main CI and requires a successful advisory audit within24hours.
Preserves the concurrent reviewed discovery work: eight unapproved candidates,
one first-party selection instruction and ten non-installable pack proposals.

## Engineering OS0.1.0 — 2026-11-27

Adopts the owner's L01–L12 target, preserving SDK1.0.0 and all existing motion/CLI
interfaces. Adds evidence-aware CLI projections and bounded upstream discovery.
Orchestration, policy routing, recovered Chromium runtime and additive Motion SDK
are independently reviewed modules; consult exact test receipts before adoption.
Adds400new Canvas2D motions, Universal Motion SDK/Studio, selective offline
registration, fresh Chromium/Lighthouse/axe gates, bounded secret/AST/dependency
audits and release-provenance validation. Preserves legacy motions and SDK1.0.0.
No product isolation, real model access or production deployment is implied by
this hub change. Private project/source recovery evidence remains restricted.

## Engineering SDK1.0.0

Released at12f067d42c2bcad4256e3aa130503044af16e5b3. Adds checksummed offline
registration/integrity, private-target and release-receipt validation, selective
skills/tool discovery and local read-only MCP. Existing product runtimes unchanged.
