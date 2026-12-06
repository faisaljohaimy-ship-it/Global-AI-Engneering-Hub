---
name: junit-report-budget-review
description: Check one authorized JUnit XML report against a minimum executed-test count and a maximum failure count.
license: MIT
---

Identify one authorized JUnit report and the acceptance thresholds. Stage the runtime from `tools/junit-report-budget/requirements.lock` in a disposable local environment. Run the check in a read-only, network-isolated workspace using the reviewed interpreter.

```sh
"$F1_JUNIT_PYTHON" -I -B tools/junit-report-budget/check.py --workspace "$AUTHORIZED_REPORTS" --min-cases 12 --max-failures 0 test-report.xml
```

Report executed, failed, error and skipped totals. The minimum covers executed test cases rather than skipped entries. The result describes only the supplied report.
