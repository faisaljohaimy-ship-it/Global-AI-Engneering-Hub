---
name: gaie-upgrade
description: GAIE Master Upgrade Engine — comprehensively upgrade an existing project from its current state, or run a scoped pass for performance or defect repair. Use when the owner asks to upgrade, develop, improve, speed up or fix a project («طور سديد», «سرّع سديد», «أصلح أخطاء سديد», "upgrade Sadeed", "speed up", "fix errors"), or when the router returns engine MASTER_UPGRADE.
argument-hint: "[project] [scope]"
---

1. If no router plan is in context, run `gaie-master-router` first with the owner's
   words; continue only when it returns `engine: MASTER_UPGRADE` with a resolved
   target. Honour its `scope` (comprehensive, focused, performance, self-healing).
2. Work only in the verified target's isolated worktree. Before each workstream's
   write, require explicit operator approval, a matching target and branch, and a
   host grant limited to its assigned paths. Stop at planning when the
   workspace or the grant is missing.
3. Read the master prompt and follow its steps in order. Print it with the loader
   from the first location that exists, and stop if it reports drift, a missing file
   or a symlink:
   - hub checkout: `python3 engineering_os/master_docs.py show MASTER_UPGRADE`
   - plugin: `python3 "${CLAUDE_PLUGIN_ROOT}/engineering_os/master_docs.py" show MASTER_UPGRADE`
   - registered project: `python3 .engineering/gaie/master_docs.py show MASTER_UPGRADE`
   - user-level bootstrap: `python3 ../gaie-master-router/engine/master_docs.py show MASTER_UPGRADE`,
     relative to this file
   Only an install without a loader reads the file directly: `prompts/MASTER_UPGRADE.md`,
   `${CLAUDE_PLUGIN_ROOT}/prompts/MASTER_UPGRADE.md`, `.engineering/gaie/MASTER_UPGRADE.md`
   or `MASTER_UPGRADE.md` beside this file; then report that its bytes were not verified.
4. Staff an upgrade route (`intent: upgrade`) with the standing team of
   `governance/policies/agent-team.json` (Team step). Staff `agents.team` from the
   plan; record each role without work as omitted with a reason. Start each staffed
   role as a `gaie-specialist` agent with its role id and one work item, then that
   role's reviewer, never the role itself. Before every start, in every pass, run the
   plan's `agents.concurrency.admit` command, in the folder of the `hub.py` or
   `gaie_router.py` that made the plan, with `--class heavy` for work that runs a full
   suite, a browser build or a render, `--class lean` otherwise, and `--running` the
   number of agents running now; start only on exit 0. On a rate-limit or usage-limit
   message start nothing more and let running agents finish; after the reset add
   `--resume-from N` (N agents ran at the signal). A performance or
   repair pass has no standing team: staff it from the plan's workstreams.
5. Start with the inventory (`hub.py inventory <checkout>` or
   `gaie_inventory.py <checkout>` beside the router) and complete its coverage matrix;
   record a measured baseline before changing anything.
6. Load supporting skills only as needed (`security-review`, `universal-motion`,
   `digital-motion`, `chromium-engineering`, `headroom-context-engineering`,
   `hub-capabilities`). Media work goes through `gaie-cinematic`.
7. Finish with independent verification, a documented pull request and the delivery
   evidence from the prompt. Production release goes through `gaie-release`.
