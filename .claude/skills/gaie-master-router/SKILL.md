---
name: gaie-master-router
description: Route an owner's natural-language engineering command, in Arabic or English, to the right GAIE engine. Use when the owner asks to build a new system, upgrade or develop a project, speed it up, audit or inspect it, fix its errors, upgrade its videos, upgrade all projects, or release it — e.g. «طور سديد», «ابنِ نظامًا جديدًا», «سرّع سديد», «افحص سديد», «أصلح أخطاء سديد», «طور فيديوهات سديد», «طور جميع مشاريعي», «انشر سديد», "upgrade Sadeed", "build a new system".
---

Turn the owner's sentence into a verified plan before doing any work.

1. Use the reviewed deterministic router and pass the owner's exact words as a
   single argument. `${CLAUDE_SKILL_DIR}` is this skill's base directory. Run the
   first entry point that exists, in this order:
   - `python3 "${CLAUDE_SKILL_DIR}/engine/gaie_router.py" route` (bootstrap install,
     project scope `<project>/.claude/skills/...` or user scope `~/.claude/skills/...`);
   - `python3 "${CLAUDE_SKILL_DIR}/../../hub.py" route` (plugin install: the plugin
     root is a copy of the hub);
   - `python3 .engineering/gaie/gaie_router.py route` (project registered with
     `pack:gaie-factory`);
   - `python3 hub.py route` (the hub checkout itself only).
   Pass `--workspace <checkout>` only to validate an identified workspace. Routing is
   planning.
2. If the status is `needs-clarification`, relay the reason and ask the owner. Never
   guess a project or repository, and never act on a suggestion the router did not
   select. A project missing from the registries must be registered first (private
   projects in `$GAIE_HOME/projects.json`, outside Git).
3. Inspect `skill_plan` before the primary engine. Require `coverage_complete: true`
   and report every blocker when `ready` is false. Apply the instructions of each
   entry in `selected` when its phase is reached; the router skill already in progress
   is not recursively invoked. Never invoke `not_applicable` entries.
   `instructions_available` describes local instructions. The `available` field
   also accounts for the required files. Keep `executed: false` until the current
   host records separate invocation and result evidence.
4. For a read-only plan, pass its verified checkout and scope to the restricted
   `gaie-audit` review or request a governed `master-audit` result. Return the
   report in the conversation. If the boundary cannot be verified, stop with
   that blocker.
5. For other routed plans, use the named skill and respect `write_allowed`,
   `read_only`, `prohibited` and every gate. Verify each target and enforce a
   separate host grant before writing.
   For "all projects", prepare an independent branch and plan per project; one
   project's failure or missing access never blocks or touches another.
6. For a build or upgrade, staff `agents.team`, the standing team of
   `governance/policies/agent-team.json`: each role works its items through the
   `gaie-specialist` agent or is recorded in `omitted` with a reason. Run waves no larger
   than `effective` from `agent_team show --intent <intent>` and never more than
   `agents.maximum` at once. When `agents.team_policy.status` is `not-installed`, say so.
   Other intents and a missing policy use the workstreams as an upper bound; use fewer
   when work is not independent. When a selected skill is unavailable, report its
   blocker and follow any required verified Hub or pack dependency.
7. Keep this routing step free of memory writes and checkpoints. A separately
   authorized development phase may update state within its own grant.

### Superpowers inside F1

After a verified routing plan reaches its existing debug, test, review or
verification phase, use the Superpowers step below as a quality aid. Do not
start a separate workflow or re-run a phase already covered. Skip this step for
ordinary prompts, unresolved plans, unavailable plugin evidence, or a host
whose automatic Superpowers workflow duplicates F1.

From the verified hub checkout run:

    python3 -B skills/ultra-context-optimization/scripts/optional_profile.py ENGINE PHASE

Use the native engine (claude-code or codex) and the current phase (debug,
test, review or verify). Add --verified-skill NAME only for an exact skill
listed by the current host as installed, enabled and reviewed; check the plugin
source and session hooks as described in the optional integration guide.
Use --already-covered if the current F1 plan already provides the same work.

A non-null result identifies one skill. Invoke only that skill through the
current host's native skill mechanism within the existing F1 grant. Do not
install from a session, add agents, broaden permissions, or spend additional
API credit. If invocation fails or the host has no usable plugin, continue
using the existing F1 path without marking Superpowers executed. Keep invocation
and verification evidence separate from the selector's recommendation.

The plan is routing evidence only. Repository access, skill invocation, tests and
deployment each need their own evidence in the final report.
