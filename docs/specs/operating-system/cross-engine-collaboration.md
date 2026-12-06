# Cross-engine collaboration: owner-requested governance amendment

Receiving base: `3798102f4c3efdf992e559afd80f8e99ef49467a`. This is a proposed governance change, not evidence of provider access or automatic activation.

## Operating model
ChatGPT, Codex and Claude Code are complementary engines. Prefer the most suitable available engine for an authorized task rather than tying ordinary capabilities to a model forever. Use the existing router, component-ownership policy, agent-team admission limits and private task coordination. Keep reviewers independent of producers. If a quota is exhausted or a session fails, hand off the checkpoint and outstanding scoped work, not secrets or unreviewed permissions.

## Protected component transition
The current Context7 lock, existing Claude work and PR #32 are preserved. This proposal adds no grant and does not merge or activate that integration. Existing review and security gates remain in force. A protected recovery assignment must be approved by the authenticated owner and an independent reviewer under the trusted receiving policy. An exact-head acceptance grant, if implemented and approved, should bind the repository, merge-base SHA, head SHA, branch, exact changed paths, authorized engine, offline scope, approval evidence, expiration and revocation. Governance, guard dependencies, workflow and code-owner changes must remain outside delegated recovery scope. Agent admission controls (the team policy, implementation, role registry and regression tests) are also nondelegable: an otherwise exact and approved recovery grant cannot change them. The adjacent admission-policy and role-registry JSON paths used by the vendored loader are protected too, because their presence can override the canonical governance files. Ordinary admission-policy improvements require a separate reviewed governance change. Branch names and self-declared completion are not authentication.

After an independently reviewed governance migration, record each approved assignment on the trusted receiving branch before relying on it. Only the authorized lane may implement the named component recovery. The exact revision must pass the required tests and independent security review before merge; live network, provider billing, deployment and corporate access remain separate gates. Completion can be attested by the formally assigned engine plus an independent reviewer once the owner has approved the replacement rule. Preserve all original Claude Code history, source-bound receipts and pending decisions. A proposed policy file alone does not authorize a protected edit.

## Context and costs
Use the existing ultra-context-optimization skill first. An independently connected documentation tool may answer public library questions without changing the Hub component. The approved local Headroom SDK is opt-in and only for eligible logs or tool JSON. Store originals outside Git; protect owner instructions, secrets, exact source, errors and test evidence. Do not claim quota savings without measured provider usage.

## Acceptance
1. An ordinary engineering request is routed to the best eligible available engine.
2. A failed or quota-limited engine hands over only unfinished authorized work.
3. An unavailable capability never silently causes unauthorized fallback.
4. A protected assignment cannot modify its own authority, review or security controls.
5. Mock runs, native invocation, live calls and production results are reported separately.
6. Existing required checks and isolated project runtimes remain intact.
7. ChatGPT/Codex/Claude integration is tested on each actual host before claiming automatic activation.

This change is staged for review. It must not be used to bypass the existing trusted-base ownership checker or to authorize corporate or paid resources.

### Narrow offline recovery boundary

The trusted receiving policy must enumerate eligible leaf paths separately from each exact-head grant. Both lists start empty in this migration; no recovery is authorized merely by proposing it. The offline acceptance exception rejects gate-bearing directories (CI, governance, scripts, SDK, tests, engineering runtime, hooks, host plugins, activation/catalog and master prompts) as well as explicit security and Context7 guard/probe/configuration/surface files, even if a grant and eligibility list name them. These broad exclusions apply to delegated recovery, not to ordinary independently reviewed engineering changes. Any required change to those controls goes through a separate protected migration. The validator is an offline acceptance check, not host authorization or proof of independent approval.

## High-throughput execution and host activation (policy 1.1.0)

For a full architecture delivery, build or upgrade, account for all twenty registered roles. Use native workers where the actual host supports them, schedule disjoint scopes in waves at the maximum effective safe concurrency, and record omitted roles with alternative coverage. For narrow repairs, choose the team that maximizes measured completion rather than generating unnecessary work. Never turn a staffing plan into an execution claim. Preserve admission and quota back-off, private worktree leases, protected component boundaries and independent review.

Resume an existing checkpoint before new planning; use selective discovery, pinned dependency caches, idempotent setup and dependency-aware incremental tests while developing. Required integration and security suites still run at the final exact revision. Record actual host repository binding, environment capabilities, worker identifiers, elapsed time and fresh-session activation. Temporary container changes are not account-wide settings. A missing repository environment must be resolved through the supported account configuration, not by claiming a GitHub comment launched implementation.
