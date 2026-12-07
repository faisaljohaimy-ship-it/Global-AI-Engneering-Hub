# Fixed Helm ConfigMap render proof

Render one embedded synthetic ConfigMap chart with fixed ALPHA and BETA values. Both profiles are rendered twice in isolated client-only mode. The result requires byte-stability and exactly the expected single `data.message` difference. The replay checks both rendered manifests with F1's strict Kubernetes 1.35.0 ConfigMap schema.

Use the official Helm `v4.3.2` Linux amd64 archive with SHA-256 `d1c0278d46beab79582d7e50f5b3dc206944ba8e577cde618513fd07daa53983`. The publisher signed its checksum with key `208DD36ED5BB3745A16743A4C7C6FBB5B91C1155`. The adapter verifies the exact static executable SHA-256 `876242ea89b1fc07692e179d9abdc47028979fb64b20d85448e85193c8b04931` and mounts the checked descriptor read-only. Use read-only executable permissions such as `0500`.

```sh
python3 -I -B scripts/probe_helm_fixed_configmap_render.py /path/to/reviewed/helm /path/to/reviewed/kubeconform
```

The only mounted chart and values come from reviewed local fixture bytes. Helm runs in an empty network namespace with client dry-run, hooks and test hooks disabled, DNS disabled, dependency fetching disabled and Helm package verification disabled. The independently verified detached publisher signature concerns provenance of the executable.

[Official release](https://github.com/helm/helm/releases/tag/v4.3.2) · [Publisher KEYS at the pinned revision](https://github.com/helm/helm/blob/8346aaa55e7161f7c547212d0a87f01367976727/KEYS) · [Pinned client rendering implementation](https://github.com/helm/helm/blob/8346aaa55e7161f7c547212d0a87f01367976727/pkg/cmd/template.go) · [Apache-2.0 license](https://github.com/helm/helm/blob/8346aaa55e7161f7c547212d0a87f01367976727/LICENSE)
