# F1 optional integration: Superpowers

## Superpowers

Upstream: https://github.com/obra/superpowers (MIT).
Discovery pin v7.0.2, commit 22f0b463e7a5e579904dd6211a520321035526f7:
https://github.com/obra/superpowers/releases/tag/v7.0.2 .
This is a version to review, not an approval or installation receipt. Confirm
the exact installed source/version and license through the official host before
allowing the skills. Do not silently update or fetch an unpinned script.

- Claude Code: this checkout ships four pinned, MIT-licensed project skills in
  .claude/skills: systematic-debugging, test-driven-development,
  requesting-code-review, and verification-before-completion. Open a new
  Claude Code session in a trusted F1 project checkout to discover them. Do not
  also install the account-wide plugin for F1; its startup hook may duplicate
  F1 routing. This release does not change user settings or grant permissions.
- Codex: inspect the Plugins UI (CLI /plugins); only if absent and approved,
  select the official Superpowers plugin. Verify separately in both hosts.
- Disable optional telemetry through the official
  SUPERPOWERS_DISABLE_TELEMETRY setting, not by changing authentication.
- F1 retains control of route, task leases, independent review, scoped tools,
  approved agent count, budgets and release checks. Do not run a parallel
  Superpowers workflow or launch its additional agents by default. Review
  native session-start hooks and prove they do not conflict with F1. If they
  cannot be used selectively without a duplicate workflow, keep that plugin
  disabled for F1 rather than modifying protected hooks.
- In the existing F1 task, use quality_skill(engine, intent, verified_skills,
  already_covered=...) in scripts/optional_profile.py to select at most one
  reviewed skill for the current host. Read and execute it through the host's
  supported skill mechanism only within the existing F1 grant. No skill is
  selected for ordinary requests, missing evidence or work already covered.
  The selector itself neither loads nor runs the plugin.
- Acceptance: fresh Arabic/English sessions in each actual host, a failing
  test/debug task that invokes exactly the chosen skill, independent review,
  no duplicate stages, unchanged grants, ordinary-prompt abstention, and rollback.
  Installation alone is not successful invocation. No extra metered test calls.

## Offline verification

Run from the repository root:
python3 -m unittest discover -s tests -p test_f1_optional_integrations.py

Tests verify local selection, duplicate avoidance, and absence of an external
receipt adapter. They are not evidence of native Superpowers invocation.
