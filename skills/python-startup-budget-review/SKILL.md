---
name: python-startup-budget-review
description: Audit a reviewed Python entry point's local startup time against an explicit millisecond budget with pyperf.
---

1. Confirm the authorized entry point and agreed median millisecond limit. Prepare a disposable source directory with synthetic input and no credentials. The script must exit successfully by itself.
2. Make the [pinned pyperf runtime](../../tools/pyperf-startup-budget/README.md) available. Run `python3 tools/pyperf-startup-budget/check.py --runtime <reviewed-runtime> --workspace <authorized-dir> --entry <relative-script.py> --max-ms <limit>`.
3. Report median time, sample count, threshold and exit status. Compare results on the same machine and runtime. Exit 1 means the budget was exceeded. Exit 2 means the local measurement was unavailable.
4. Limit the conclusion to startup of the local synthetic process. Service latency under load requires a separate test.
