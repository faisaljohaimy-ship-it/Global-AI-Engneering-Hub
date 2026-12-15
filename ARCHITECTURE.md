# F1 Engineering Architecture

## Engineering constitution for Codex and Claude Code

This section is a mandatory session contract for Codex and Claude Code when
their active checkout is this repository. It also applies to an authorized
linked project only once that project has installed a reviewed, version-pinned
F1 entry point. It does not grant account access, permissions, spend or release
authority. The root [AGENTS.md](AGENTS.md) points Codex here; Claude Code starts
from [CLAUDE.md](CLAUDE.md), which imports the shared repository instructions.

1. **Start in the current session.** Before engineering work, identify the active
   checkout, revision and scope. Apply F1 to the request that opened the session;
   do not wait for the user to say “use F1” or for another session. For an Arabic
   or English engineering request, run the existing local F1 router
   (`python3 hub.py route "<owner request>"` in this checkout) and follow its
   selected skill. Pass the request as data, never as executable shell text;
   do not persist raw prompts or secrets. Treat a route as a plan, not evidence
   of execution. If scope or routing is unclear, ask; if the router is
   unavailable, state the blocker before any consequential action.
2. **Classify every request, load only what is needed.** An ordinary question may
   be answered directly without an additional model call, external tool, MCP
   lookup or subagent. For engineering requests, load just the selected skill,
   relevant layer contracts and necessary source files. Do not reload the full
   architecture, catalog or team roster for every message. Automatic policy
   discovery and deterministic prompt interception are separate; do not claim
   a host hook is installed or active without a host-specific receipt.
3. **Delegate within the standing owner authorization below.** G-S (`gaie-specialist`) implements
   a scoped work item with a role ID, approved paths and acceptance checks.
   G-V (`gaie-verifier`) independently reviews the result with read-only access;
   the implementer cannot approve its own work. Follow the standing team policy
   for build and upgrade staffing, recording omitted roles and the reason.
   The roster is not a running agent fleet. Record actual invocation and
   outcome; if a host does not expose the agent, report that limit rather than
   substituting silently. MCP access stays in the authorized host and follows
   `governance/policies/component-ownership.json`; do not widen agent tools.
4. **Verify in the host being claimed.** Local tests, file presence and a routing
   receipt are not native activation. For each host, use a new session in the
   intended checkout and record the pinned revision, a normal question, an
   Arabic request, an English request and a separate agent invocation when
   authorized. Do not use paid inference or change global settings without
   applicable authorization. Keep this policy enabled when the session is in
   scope; no continuously running daemon or universal cross-project activation
   is implied.
5. **Gate delivery.** Preserve ownership and branch protections. Report the
   changed files, source revision, exact test scope and outstanding blockers.
   Do not call a layer, integration, agent, release or savings verified without
   corresponding evidence. Roll back policy changes through normal Git review.

### Standing owner delegation for engineering work

In every configured Codex or Claude Code session, route each request through F1.
The owner's in-scope engineering request authorizes routine reads, worktree
edits, local tests and native delegation within its declared scope. Do not
request a separate confirmation merely to invoke an eligible agent, use a
reviewed local skill or tool, or perform those routine steps. A read-only
request remains read-only. The request does not grant any account privileges.

At the first eligible build or upgrade in a session, assess the full 20-role
roster and staff distinct, useful assignments in waves within host capacity.
If the host permits, use every role with a valid assignment; record skipped
roles and why. Reuse agents or their results across related requests; do not
relaunch the roster for every prompt or start agents for ordinary conversation.
Keep worktrees and grants separate, G-V review read-only, and report native
invocation IDs, handbacks, peak concurrency and host blockers.

This delegation does not allow account takeover, access to owner credentials,
privilege changes, disclosure of private data, new spend, publishing or deploying
without the applicable authorizations. Never disable isolation, branch protections,
component boundaries, or independent review. Do not count this policy text as
proof that a host supports or ran an agent.

F1 is the twenty-layer engineering architecture of the Global AI Engineering
Operating System (GAIE OS). Use F1 as the default engineering control plane for
authorized projects in supported environments.

Use the [repository instructions](AGENTS.md) and the
[layer registry](governance/layers.json) to select capabilities for each task.
Apply the relevant layers, specialist roles, tools, skills and integrations
within the project's scope, component ownership, host permissions and budget.
Bind verification to the exact revision and require independent review and
the applicable release gates before publishing.

The owner's official target is a shared engineering control plane with independent
product repositories, data, permissions and production runtimes. The hub provides
reviewed capabilities during development/build; its availability is never a product
runtime dependency. Preserve the existing modular implementation and API contracts.
Use a modular monolith first. Distributed services, Kubernetes and paid/GPU services
require measured need, actual capacity and budget authorization.

The architecture has twenty layers. L01–L12 are the original twelve; L13–L20 extend them
over modules that already exist in this tree. The machine-readable registry is
`governance/layers.json` (contract: `docs/specs/gaie-20-layers/CONTRACTS.md`); the
per-layer specification is `docs/specs/gaie-20-layers/LAYERS.md`.

| Layer | Target responsibility | Current evidence boundary |
|---|---|---|
|L01 Owner, Policy & Governance|Access, policy, budget, approvals, audit|Local policy/receipt validators; provider administration is separate|
|L02 AI Intelligence & Model Routing|Models, routing, evaluation|Deterministic policy routing; actual model access must be evidenced|
|L03 Adaptive Agent Orchestration|Specialist ownership, priorities, handovers|Explicit invocations/file-state coordination; no continuous daemon claim|
|L04 Engineering Control Plane|Registries, SDK, knowledge, discovery|Existing CLI, checksummed SDK and additive operational commands|
|L05 Universal Integration Intelligence|MCP,A2A,ACP,REST,GraphQL,webhooks,CLI,events|Local MCP/CLI implemented; other protocols remain per-adapter candidates|
|L06 Software Engineering|Web/backend/mobile/enterprise/SaaS/reuse|Existing shared skills; project implementations remain private|
|L07 Data & Knowledge Intelligence|SQL,RLS,RAG,vectors,analytics,ML|No shared production database provisioned; project-level verification required|
|L08 Cinematic, Motion & GPU|Browser,GPU,3D,video,motion,spatial|Preserve verified CSS/WAAPI/WebGL; new engines need their own runtime proof|
|L09 Security & Quality Intelligence|Threat boundaries,scans,tests,budgets|SHA-pinned CI and test/audit evidence; no blanket compliance claim|
|L10 Independent Product Ecosystem|Eight current spokes and future products|Private registry outside public Git; local preparation differs from remote completion|
|L11 Cloud & Deployment Intelligence|Independent environments,CI/CD,preview,rollback|Existing provider projects preserved; incomplete permissions block relinking|
|L12 Continuous Technology Intelligence|Technology/dependency/security/cost/health discovery|Read-only discovery and reviewed update proposals; no automatic execution|
|L13 Advanced Engineering Reasoning|Constraint planning, decision review, root-cause ranking|Deterministic ranking of supplied alternatives and schedules; no model reasoning or inferred causality|
|L14 Persistent Engineering Memory|Project knowledge, decisions, failures, checkpoints|Private file-backed memory outside Git; lexical retrieval, not embeddings; checksums detect corruption only|
|L15 Requirements & Specification Intelligence|Owner commands to clauses, targets and acceptance traces|Deterministic command parsing, requirement specs and bounded request validation; no model interprets the command|
|L16 Autonomous Software Factory|Artifact lifecycle gates from plan to verified release|Generates, tests and evidences independent applications in a private workspace; publishing is approval-gated and nothing is deployed|
|L17 Self-Healing & Recovery Intelligence|Diagnosis, repair proposals, repair verification|Bounded repairs validated by the target's tests on an isolated copy; that code runs as child processes, OS isolation per SEC-07|
|L18 Advanced Cinematic Intelligence|Original-motion proof, selection, engine-native motions|Source-bound inventory and engine-motion resolution; every render needs its own browser receipt|
|L19 Engineering Economics & Resource Intelligence|Usage, cost, quota and context budgets|Offline accounting over supplied ledgers; tokens, cost and subscription quota stay separate|
|L20 Independent Engineering Assurance|Source-bound evidence, independent review, release provenance|Source-bound test, scenario and review receipts; a reviewer never reviews its own work or its owned paths; hashes do not authenticate reviewers|

Dependencies (`depends_on` in the registry; an arrow points from a layer to a layer it
uses; the graph is acyclic and every edge points to an earlier layer):

```mermaid
flowchart BT
  L02 --> L01
  L03 --> L01 & L02
  L04 --> L01 & L03
  L05 --> L04
  L06 --> L04 & L05
  L07 --> L04
  L08 --> L04 & L06
  L09 --> L01 & L04
  L10 --> L01 & L04 & L06
  L11 --> L09 & L10
  L12 --> L04 & L09
  L13 --> L02 & L03
  L14 --> L04 & L07 & L09
  L15 --> L06 & L13 & L14
  L16 --> L06 & L09 & L11 & L13 & L14 & L15
  L17 --> L09 & L12 & L13 & L14
  L18 --> L08 & L13
  L19 --> L01 & L02 & L12
  L20 --> L01 & L09 & L11 & L13
```

The same graph by depth (a layer sits one tier above its deepest dependency):

```
tier 8   L16 factory ........... L06 L09 L11 L13 L14 L15    L20 assurance .... L01 L09 L11 L13
tier 7   L11 cloud ............. L09 L10                    L18 cinematic+ ... L08 L13
tier 6   L08 motion/GPU ........ L04 L06                    L10 products ..... L01 L04 L06
         L15 requirements ...... L06 L13 L14                L17 healing ...... L09 L12 L13 L14
         L19 economics ......... L01 L02 L12
tier 5   L06 software .......... L04 L05                    L12 tech intel ... L04 L09
         L14 memory ............ L04 L07 L09
tier 4   L05 integrations ...... L04                        L07 knowledge .... L04
         L09 security .......... L01 L04
tier 3   L04 control plane ..... L01 L03                    L13 reasoning .... L02 L03
tier 2   L03 orchestration ..... L01 L02
tier 1   L02 model routing ..... L01
tier 0   L01 owner, policy & governance
```

Evidence: a layer is never complete because a name, a file or a document exists.
`python3 hub.py layers` prints each layer's status from its latest receipt (UNVERIFIED
when there is none or it no longer matches the files). `python3 hub.py layers --verify
[--layer Lxx] [--state DIR]` runs every test the layer lists in a fresh subprocess and
writes a receipt, in a private state directory outside Git, bound to the SHA-256 of the
layer record, its tests and every in-tree source they imported; editing any of them
withdraws VERIFIED. Node tests are reported as skipped, never as passed, when node is
missing.

`python3 hub.py architecture` reports these twenty layers and their evidence mapping;
L01–L12 keep every field of the twelve-layer projection (`engineering_os.control:architecture`).
`capabilities`, `integrations`, `motions` and `health` report their own tested
surfaces rather than treating catalog names as installed tools. Operational counts
require receipts tied to current source checksums and actual test results.

Lifecycle:DISCOVERED→REVIEWED→APPROVED→INSTALLED→OPERATIONAL→TESTED→PROJECT_VERIFIED.
Review upstream identity, immutable revision, license/commercial use, security,
dependency compatibility, privacy and cost before advancing. A protocol handshake
is not an agent-host invocation; API presence is not a successful GPU render;
simulated tests are not live data/provider evidence. Details live in the versioned
spec and capability records. Keep confidential inventories out of this public hub.

Existing reference architecture remains in docs/ARCHITECTURE.md. Existing imports,
motion catalog and SDK1.0.0 remain supported; new package facades are additive.
