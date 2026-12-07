---
name: toml-syntax-validation
description: Validate one authorized TOML snapshot against explicit TOML 1.0 or TOML 1.1 syntax, including duplicate keys and multiline inline tables.
---

Choose one relative UTF-8 TOML file under the authorized workspace. Choose version 1.1 for a contract that permits multiline inline tables or trailing commas inside inline tables. The default is 1.0.

```sh
python3 -I -B tools/tombi-toml-syntax/check.py --workspace WORKSPACE \
  --tombi REVIEWED_TOMBI --toml-version 1.1 relative-config.toml
```

Report version, exit and syntax diagnostics with input line and column. The input remains read-only. Exit 0 means accepted syntax, exit 1 reports syntax errors, and exit 2 means scope or runtime was refused. Schema validation and project configuration are separate workflows.
