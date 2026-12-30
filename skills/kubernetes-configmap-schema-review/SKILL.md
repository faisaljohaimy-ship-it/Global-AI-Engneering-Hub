---
name: kubernetes-configmap-schema-review
description: Validate one authorized core/v1 Kubernetes ConfigMap manifest against the pinned local Kubernetes 1.35.0 strict schema.
---

Select a relative YAML or JSON file containing one authorized core/v1 ConfigMap. The input limit is 128 KiB. Use the reviewed static kubeconform Linux amd64 release documented in the adapter README.

```sh
python3 -I -B tools/kubeconform-configmap/check.py --workspace WORKSPACE \
  --kubeconform REVIEWED_KUBECONFORM configmap.yml
```

Report the result, API version and diagnostic category. Exit 0 means local schema validation passed, exit 1 means the manifest failed validation, and exit 2 means the scope or runtime was refused. Kubernetes cluster admission, controller behavior and rollout require separate evidence.
