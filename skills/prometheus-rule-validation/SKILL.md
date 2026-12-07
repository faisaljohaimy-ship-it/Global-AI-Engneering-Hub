---
name: prometheus-rule-validation
description: Check one authorized local Prometheus alerting or recording rule YAML document, including PromQL syntax, without starting a server.
---

Select one relative UTF-8 YAML rule file of at most 128 KiB in the authorized workspace. Use the pinned Linux x86-64 Promtool binary detailed in the adapter README.

```sh
python3 -I -B tools/promtool-rule-validation/check.py --workspace WORKSPACE \
  --promtool REVIEWED_PROMTOOL rules.yml
```

Report the validation exit and sanitized findings. Exit 0 includes the rule count, exit 1 identifies an invalid rule, and exit 2 reports a scope or tool refusal. This check validates the rule document and expression syntax. Alert evaluation against live metrics requires separate authorization and evidence.
