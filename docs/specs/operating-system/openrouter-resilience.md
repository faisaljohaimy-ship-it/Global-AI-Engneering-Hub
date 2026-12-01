# OpenRouter and resilient acceleration — issue 56

Owner scope: incorporate the existing OpenRouter account and useful acceleration
alternatives. Base: main `552abe6ca32b7d4420d0f8b9a4992d1c31581027`.
Delivery branch: `codex/gaie-56-openrouter-resilience`. This additive lane keeps
the existing release candidate and protected component work separate.

## Accepted design

Reuse the existing deterministic `engineering_os.model_router` as the eligibility
gate. Add an explicit OpenRouter adapter for authenticated metadata and text-only
inference. Keep selection and discovery offline. Reuse credentials in their
owning host; an account activation is not proof that another host has that key.

Keep the first implementation in the modular Python control plane, using the
standard library. No new routing service, package dependency, GPU rental, paid
subscription or persistent daemon is required. Native coding engines remain
distinct from gateway models. Installation of a personal workflow skill does not
prove another application's instruction loader or tool integration is active.

## Acceptance matrix

| Requirement | Implementation | Evidence |
| --- | --- | --- |
| Existing binding is reused without disclosing a key | Environment-bound adapter; inactive n8n metadata workflow with no exported credential binding | Missing-key and metadata sanitation tests; separate live verification still required |
| Discovery never spends or executes candidates | `hub.py toolchain`; six discovery-only model placeholders including OpenRouter | `test_toolchain.py`, existing `test_model_router.py` |
| Every model attempt preserves project and policy gates | Existing selector, fresh evaluator and explicit admission callback per attempt | Adapter policy, stale-evidence, privacy and budget tests |
| Outages have bounded recovery | Single approved model/provider per attempt; local classification, deadlines, capped attempts and Retry-After | Synthetic transient, timeout and cap tests |
| Denial or uncertain completion cannot be replayed silently | Terminal authentication, authorization, budget, moderation, malformed/partial output and unknown POST outcome | Negative adapter tests |
| Alternatives remain inspectable and compatible | 37 tool options mapped to 15 capabilities with explicit compatibility conditions | Manifest validation, no-execution/no-network tests |
| n8n can check the existing credential in its own host | Manual GET-only workflow; fixed URL, no redirects or automatic retry, sanitized final receipt | Structural check and saved-expression tests; no live n8n claim |
| Cross-host execution instructions stay consistent | Installed personal `gaie-resilient-execution` skill and governing contract in `docs/ACCELERATION.md` | Skill validation and independent review; actual loading by other hosts remains separate |

## Task plan

1. Refresh the known repository, preserve existing worktrees and verify branch identity.
2. Capture baseline router tests and existing health/integration inventories.
3. Implement provider adapter, n8n workflow and discovery projection in disjoint worktrees.
4. Review each writer's output independently; integrate exact commits and run focused tests.
5. Publish a reviewable branch/PR with exact revision and evidence. Require the existing
   repository merge gates; a local test or review comment is not a formal approval.
6. Perform authenticated checks only where the existing binding is available. Keep
   missing authentication explicit and continue independent authorized work.

## Staffing

Actual host capacity for this session is four concurrent agents including the root,
even when the repository's theoretical limit is larger. All active workers are
agents in this host; no native Claude Code worker or continuous background team is
implied. Writers use separate worktrees and advisory leases; leases are coordination,
not OS authentication. Resource admission is checked before launching work.

| Standing role | Assignment or reason omitted |
| --- | --- |
| chief-engineering-architect | Root: integration scope and existing architecture |
| twenty-layer-architecture-engineer | Root: compatibility with L02/L05/L09/L19/L20 |
| control-plane-integration-engineer | Provider writer: separate adapter; root: CLI |
| engineering-reasoning-engineer | Omitted: no reasoning-engine implementation change |
| persistent-memory-engineer | Root: existing private task checkpoints |
| knowledge-intelligence-integration-engineer | Omitted: no knowledge backend change |
| master-build-engine-engineer | Omitted: no build-engine change |
| master-upgrade-engine-engineer | Root: scoped upgrade plan |
| nl-router-project-registry-engineer | Omitted: existing router used, no parser changes |
| adaptive-agent-orchestration-engineer | Root: bounded workers, explicit ownership |
| context-token-economics-engineer | Skill writer: scoped reads and measured routing workflow |
| cinematic-production-engineer | Omitted: inventory only, no media production |
| motion-sdk-animation-engineer | Omitted: no motion implementation change |
| gpu-3d-digital-twin-engineer | Omitted: no GPU work or provisioning |
| agent-isolation-security-engineer | Independent reviewer: fixed endpoints and execution boundaries |
| enterprise-security-privacy-engineer | Independent reviewer: credentials, denial and response sanitation |
| testing-self-healing-engineer | Writers: focused tests; root: integrated regression checks |
| independent-assurance-engineer | Separate reviewer of provider adapter; root reviews n8n and personal skill |
| github-integration-release-engineer | Root: isolated PR, exact-head evidence and checkpoint |
| claude-code-integration-engineer | Omitted: native Claude Code is not available in this host |

## Measurement and remaining evidence

Baseline: 15 existing model-router tests passed before changes; no inference was
performed. Local test duration is not model latency. No p50/p95 inference result,
fastest-provider ranking, token saving or cost saving is asserted without a matched
task benchmark. Benchmarks require approved models, fresh quality/pricing receipts
and actual execution authority.

The initial host does not expose an OpenRouter credential or an authenticated n8n
runtime. A browser account login is also a separate step from an API binding.
Neither the tool inventory nor the historical integration report is changed into a
live-success claim. Public artifacts contain no private account identifiers.

## Completion policy

Close each work item only after its accepted scope is evidenced. Preserve unknown
or blocked live criteria explicitly. Freeze completed evidence at its revision;
reopen for a specific defect or authorized enhancement, not unbounded rewrites.
Production release and protected ownership transitions retain their existing gates.

## Architecture and speed audit — 2026-12-01 (Asia/Riyadh)

The audit inspected PR 57 at `35f9199f1c0e2eb18ff6500bc73551a5a62c41c1`.
Its two complete Python CI runs each reported the same two integration failures:
an installation receipt still bound to the earlier `hub.py`, and three new test
files missing from the layer registry. The suites ran 2,679 tests in 694.417 and
878.338 seconds respectively. Those durations measure CI, not model inference.

The repair binds the synthetic gateway and n8n contract tests to L05, and tool
readiness to L12. L02 remains the existing offline selector. Node is declared as
an L05 test dependency; no execution permission is expanded. The existing
installation recorder was executed again: 34 bootstrap steps, no model calls,
Claude CLI unavailable and a fresh model-backed session still pending.

Independent review also reproduced a false-positive n8n metadata receipt when
`data.error` existed. The saved expression now rejects that property even when its
value is false, null, zero or empty. The regression evaluates the actual saved
expression with twelve synthetic inputs; it does not contact n8n or OpenRouter.

Both existing CI workflows now run the seven architecture/source-receipt checks
before their complete Python suites. The checks reproduced the two failures in
0.025 seconds and passed after repair in 0.039 seconds on the audit host. This
reduces time to detect this failure class; it does not shorten a successful full
suite or establish faster AI responses. All existing jobs, test suites, action
pins, permissions and required check names are preserved.

Local focused validation passed 76 tests with no skips. The L12 layer verifier
passed all five files (51 test cases). L05's strict sandbox could not find the
host's Node binary for the existing engine-motion test; four saved-expression
checks also skipped there because Node was unavailable. All eight workflow tests
and all seven engine-motion tests passed outside that sandbox. A broader local
architecture test run likewise exposed the Node runtime visibility limit; the
same Node contract passes when invoked alone. These observations do not certify
all layers or justify relaxing the sandbox. Exact-head CI remains a separate gate.

Layer receipts fingerprint Python interfaces, tests and imported sources, not
every JSON file those tests read. The integration checkpoint separately binds
the workflow JSON, acceleration manifest, every repaired file and its final Git
revision. Historical layer snapshots are not evidence for this revision.

Live OpenRouter inference, accepted-task quality and p50/p95 latency remain
unmeasured. Reuse the existing credential in its owning host before authenticated
metadata verification; apply model, endpoint and budget admission before any
generation benchmark. Publishing code does not activate that account binding.
