---
name: yaml-config-parity-review
description: Audit two authorized YAML configurations for unexpected drift, allowing only explicitly named top-level sections to differ.
---

1. Identify the reference and repeat-workload YAML files and confirm which top-level sections may differ. Each file must contain one mapping with string section names.
2. Use the [reviewed yq executable](../../tools/yq-config-parity/README.md). Run `python3 tools/yq-config-parity/check.py --binary <reviewed-yq> --workspace <authorized-dir> --baseline <reference.yaml> --candidate <repeat.yaml> --allow <section>`. Repeat `--allow` for each permitted section.
3. Report changed and unexpected sections. Comments and mapping-key order do not change the result. Scalar tags, nested mapping-key types, and sequence order matter.
4. Keep both files read-only. Exit 0 allows the observed differences, exit 1 reports unexpected drift, and exit 2 indicates an unavailable or invalid comparison.
