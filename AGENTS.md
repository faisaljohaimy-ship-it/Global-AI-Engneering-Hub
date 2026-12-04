# Engineering instructions
Use the registry as a discovery index, not an executable allowlist. Review licenses, security and pinned revisions before importing external code. No paid resources without explicit approval. Never overwrite existing project files, expose secrets, or deploy across project boundaries. Use independent branches and tests. Consult relevant skills under skills/. Never put client-specific or proprietary assets in this public repository.

Resume docs/specs/operating-system/ before changing the control plane. Inspect
`python3 hub.py capabilities`, `motions`, `health` and `integrations` for scoped
evidence. Use engineering_os.orchestration with a private state directory outside
Git for task leases/handover; coordinate exact branches/paths before editing.
Leases are advisory coordination, not authenticated OS access control. Review
ARCHITECTURE.md and source-bound receipts; do not infer tool/host/provider access
from a manifest. Claude Code availability must be tested separately from Codex.

For scoped tool-output context preparation, discover
`skills/headroom-context-engineering/SKILL.md` and
`docs/headroom-context-engineering.md`. Headroom is an optional reviewed local SDK
capability; preserve protected/short inputs and verified originals. Do not infer
native host/MCP activation, exact token/billing savings or production authority.

For an owner command in natural language (Arabic or English) to build, upgrade,
speed up, audit, fix or release a project, or to upgrade its videos, run
`python3 hub.py route "<the owner's words>"` and follow the skill it names under
`skills/gaie-*` (see `docs/GAIE_FACTORY.md`). A `needs-clarification` result means
ask; never guess a project or repository. A route is a plan, not execution evidence.
Staff every build and upgrade from `governance/policies/agent-team.json`
(`python3 -m engineering_os.agent_team show --intent build|upgrade`): the twenty roles, each
staffed or omitted with a reason, waves no larger than `effective`; a reviewer never reviews its own work.

Before a large task, and whenever a command prints a lot or code must be explored, read
`skills/ultra-context-optimization/SKILL.md`: which tool to use for which kind of content,
symbol queries, and a command wrapper that keeps originals retrievable. That wrapper is a
front end to the Headroom capability above: one store, one pinned version, one boundary.

## Exclusive component ownership

Read `governance/policies/component-ownership.json` before assigning work,
generating evidence, testing, or integrating a component. Context7, including
PR #32, is locked to Claude Code. Codex may read status only. Preserve historical
work and hand off existing evidence. Keep Context7 source, configuration,
credentials, guard, tests, and evidence generation out of Codex tasks and CI.
Exclude historical Context7 changes when delivering independent Codex work.
After all policy evidence is recorded, Codex may consume the approved capability
and verify native compatibility. Claude Code retains development ownership.


## F1 on every request

In a configured F1 session, route every request starting with the first. Do not
ask for permission merely to use F1 or to select and invoke an eligible local
skill or scoped engineering agent for an already authorized task. If the host
hook already supplied routing context, reuse it rather than rerunning the router.
Ordinary requests need no skill, agent, or MCP call. Engineering requests load
only the capabilities they need; parallelize independent work inside the team
policy and the host's capacity, never from a role count alone.

This standing default does not enlarge authority. It does not override scoped
writes, independent read-only review, Context7's ownership and egress rules,
provider or cost limits, or approvals for actions such as releases and external
data access. If a capability is unavailable, report it rather than bypassing
the gate or claiming it ran.
