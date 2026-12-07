---
name: helm-configmap-render-proof
description: Check bounded client-only Helm rendering with a fixed synthetic ConfigMap chart, exact inputs, and repeated byte comparison.
---

Use the reviewed pinned Helm binary on Linux x86_64. The tool supplies one fixed chart and two synthetic values. Run the local comparison when diagnosing whether the reviewed Helm runtime renders that fixture deterministically.

```sh
python3 -I -B tools/helm-fixed-configmap-render/check.py --helm REVIEWED_HELM
```

Report render digests and the single changed value path. The acceptance probe cross-checks both manifests with F1's pinned kubeconform ConfigMap schema. General chart rendering, deployment, external charts, registry use, cluster access and authentication are outside this fixture.
