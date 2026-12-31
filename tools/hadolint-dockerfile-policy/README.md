# Offline Dockerfile policy review

Use the [Hadolint 2.15.1](https://github.com/hadolint/hadolint/releases/tag/v2.15.1) Linux amd64 executable with SHA-256 `c7187db94eeeeca956519a6af171adc31453941a1e777961f6e680f697c8c507`. The digest matches the publisher's checksum list and release asset metadata. The release tag resolves to the GitHub-verified source commit `2eece55955ced00200be9729e9728cb7dacca505`. See the [upstream GPL v3 license](https://github.com/hadolint/hadolint/blob/2eece55955ced00200be9729e9728cb7dacca505/LICENSE).

The isolated child runs only Hadolint with a read-only filesystem, a cleared environment, and a networkless namespace. It receives one UTF-8 fixture over stdin with fixed JSON output, the style failure threshold and inline ignore pragmas disabled. The child has CPU, memory and output limits. The report contains rule codes, severity and locations. The adapter qualifies the lint path on authorized synthetic fixtures with a fresh process for each input.

The reviewed profile contains no registry or image consumer. Build and runtime behavior require separate verification.

```sh
python3 -I -B scripts/probe_hadolint_dockerfile_policy.py "$F1_HADOLINT"
```
