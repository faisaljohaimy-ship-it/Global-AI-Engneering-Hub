---
name: cue-replica-capacity-review
description: Audit a local replica capacity plan against concrete CUE constraints for replica ordering and aggregate CPU budget.
---

1. Identify one authorized JSON plan with `minReplicas`, `maxReplicas`, `cpuPerReplicaMcpu`, and `cpuBudgetMcpu` integers.
2. Run `python3 tools/cue-capacity-contract/check.py --binary <reviewed-cue> --workspace <authorized-dir> --entry <relative-plan.json>` with the [reviewed CUE executable](../../tools/cue-capacity-contract/README.md).
3. Report whether the replica range is ordered and its maximum count times the per-replica CPU stays within the budget. Equality satisfies the budget. Exit 1 reports a contract violation and exit 2 indicates invalid or unavailable input.
4. Apply the result to the supplied bounds. Cluster capacity, scheduler overhead and live behavior require separate evidence.
