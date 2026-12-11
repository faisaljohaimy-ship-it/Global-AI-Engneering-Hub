---
name: systematic-debugging
description: F1-scoped Superpowers systematic-debugging; use only for the phase chosen by the F1 router.
---

Apply only when the F1 router chooses this phase. Stay within user and F1 permissions; do not delete user work, add or launch reviewers, use external services or spend additional credit without authorization. Skip if F1 already covers the work. Record unavailable independent review rather than spawning another workflow.
Never invoke another skill from this skill.

# Systematic debugging

1. Record the observed failure, expected result, and smallest reproducible test using approved local data.
2. Compare the failing path with a known-good path. Trace the values across each relevant boundary until the first unexpected transition is identified.
3. Test one falsifiable root-cause hypothesis at a time. If repeated attempts do not explain the failure, report the missing evidence instead of guessing.
4. If F1 authorizes a fix, demonstrate a regression with the existing test harness, make the smallest root-cause change, and check for nearby regressions.
5. Report the evidence and remaining uncertainty. Leave any later phase to the router.
