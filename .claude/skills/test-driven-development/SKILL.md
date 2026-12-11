---
name: test-driven-development
description: F1-scoped Superpowers test-driven-development; use only for the phase chosen by the F1 router.
---

Apply only when the F1 router chooses this phase. Stay within user and F1 permissions; do not delete user work, add or launch reviewers, use external services or spend additional credit without authorization. Skip if F1 already covers the work. Record unavailable independent review rather than spawning another workflow.
Never invoke another skill from this skill.

# Test-driven development

1. Specify one observable requirement with an isolated, deterministic example.
2. Run the smallest regression against the unchanged behavior and confirm that it fails for the expected reason.
3. Within the current F1 write grant, implement the smallest change that satisfies it.
4. Re-run the regression and relevant neighboring tests. Refactor only while those checks remain green.
5. If implementation already exists, preserve it. Use an isolated, disposable fixture or a read-only comparison with the prior revision when appropriate. If a genuine failing control cannot be proved, report that limitation.
