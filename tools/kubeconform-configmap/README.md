# Local Kubernetes ConfigMap schema check

Validate one authorized core/v1 ConfigMap in a YAML or JSON snapshot up to 128 KiB. The adapter pins Kubernetes `1.35.0`, the strict standalone ConfigMap schema and kubeconform `0.8.0`. Bubblewrap mounts only the verified native executable and exact local schema, with an empty working directory and no network. Results expose a diagnostic category without manifest fields, resource names or local paths.

The input has one YAML document. An optional leading UTF-8 BOM and standard start/end markers are accepted. The adapter refuses additional document markers, late directives and content after the end marker.

Download the official Linux amd64 release archive with SHA-256 `9bc2bffbf71f261128533edaf912153948b7ff238f9a531ae6d34466ec287883`. Extract only the regular `kubeconform` member and give it read-only executable mode such as `0500`. The tool verifies binary SHA-256 `457722b36e98d7bdbc91525e594951ef5d7ea3a29da2d13b9b28a2fb8a5097b7`. The checked-in Apache-licensed schema is the exact vendor `v1.35.0-standalone-strict/configmap-v1.json` artifact with SHA-256 `e0eaddebd677c08aa092b2da2264d86ac4fc34eed112b9fac2945b3f00c1e9b1` and has no external references.

```sh
python3 -I -B scripts/probe_kubeconform_configmap.py /path/to/reviewed/kubeconform
```

[Official kubeconform release](https://github.com/yannh/kubeconform/releases/tag/v0.8.0) · [Pinned tool source](https://github.com/yannh/kubeconform/tree/02374e583d700721f57300fae78e11acd27ee539) · [Pinned schema](https://github.com/yannh/kubernetes-json-schema/blob/e62c03bd5a52fd34ff6ac28d083e2a300e0ae7c1/v1.35.0-standalone-strict/configmap-v1.json)
