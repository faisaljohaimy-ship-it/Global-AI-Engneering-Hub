# Unified Skill Fabric

Status: implemented on an isolated branch; verification evidence is produced by tests.

## Problem

The hub owns reviewed engineering skills, but the router historically returned only
the primary engine skill and a short supporting list. That made it impossible to
prove that every reviewed skill was considered for every request, and it encouraged
the unsafe interpretation that listing a skill meant that a host had executed it.

## Required behavior

1. Every routed or clarification request receives a deterministic `skill_plan`.
2. The plan covers every canonical `skills/*/SKILL.md` exactly once as either
   `selected` or `not_applicable`.
3. Selection is based on intent, focus and scope. A comprehensive request may select
   all domain skills applicable to its intent; a focused request stays bounded.
4. A selected skill that is not available creates a blocker. Selection never proves
   host discovery, invocation, test execution or production activation.
5. The canonical policy is closed: a newly added canonical skill without a policy row
   is rejected. A listed instruction that is missing or symlink-substituted stays in
   the accounting plan as unavailable and blocks every route that selects it. Foreign
   user skills in a shared host directory coexist and are not read or classified.
6. Clarification requests use only the classification/discovery baseline and cannot
   grant writes.
7. Existing route fields remain backward compatible. The existing `skills` field is
   the selected subset; `skill_plan` is the complete accounting record.
8. No Context7-owned path, provider setting, secret, deployment or paid service is
   changed.

## Acceptance criteria

- The canonical catalog and policy contain the same skill IDs.
- Build, upgrade, performance, repair, cinematic, audit and release routes have full
  coverage with deterministic ordering.
- A focused request does not select unrelated domain skills.
- Missing selected skills are reported as blockers and make the plan not ready.
- All 23 reviewed skill instructions are checksum-verified in the project-level Codex
  and Claude discovery directories and in the portable factory pack.
- `selection_is_execution` and every selected row's `executed` field are false.
- Router regression and standalone skill-fabric tests pass offline.

