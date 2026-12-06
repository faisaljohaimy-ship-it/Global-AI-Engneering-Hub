---
name: github-workflow-static-validation
description: Validate one authorized GitHub Actions workflow YAML document for syntax, job references, and expression contexts.
---

Select a relative UTF-8 workflow YAML file up to 128 KiB under the authorized workspace. Use the pinned Linux x86-64 actionlint binary detailed in the adapter README.

```sh
python3 -I -B tools/actionlint-workflow-validation/check.py --workspace WORKSPACE \
  --actionlint REVIEWED_ACTIONLINT .github/workflows/verify.yml
```

Report diagnostic code, line and column. Exit 0 means no standalone findings, exit 1 means findings, and exit 2 means the scope or runtime was refused. The tool works on one file and disables ShellCheck and Pyflakes. Workflow execution and repository-wide dependency validation need separate evidence.
