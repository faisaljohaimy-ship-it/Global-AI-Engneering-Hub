---
name: verification-before-completion
description: F1-scoped Superpowers verification-before-completion; use only for the phase chosen by the F1 router.
---

Apply only when the F1 router chooses this phase. Stay within user and F1 permissions; do not delete user work, add or launch reviewers, use external services or spend additional credit without authorization. Skip if F1 already covers the work. Record unavailable independent review rather than spawning another workflow.
Never invoke another skill from this skill.

# Verification before completion

1. State the exact claim, environment, and commit to verify, and identify the smallest approved check that can prove it.
2. Run the check now, read the exit status and relevant output, and record failures and skips.
3. For a regression, demonstrate a failing control in an isolated fixture or a separate read-only comparison against the previous revision; preserve user workspace state.
4. Report the observed result only. A checklist, earlier result, mock, or another person's report is not a fresh receipt for this commit and environment.
