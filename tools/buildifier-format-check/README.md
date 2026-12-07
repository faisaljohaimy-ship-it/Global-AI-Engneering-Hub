# Buildifier BUILD format check

Use this check on one authorized UTF-8 Bazel `BUILD` or `BUILD.bazel` file at the selected workspace root. It compares the source bytes with Buildifier's canonical formatting and reports the canonical SHA-256 and the first changed line on drift. Exit 0 means formatting matches, exit 1 means format drift, and exit 2 means the input or runtime was refused. The source remains unchanged.

## Reviewed runtime

The [official Bazel Buildtools v10.2.0 release](https://github.com/bazel-contrib/buildtools/releases/tag/v10.2.0) publishes a standalone static Linux amd64 executable named `buildifier-linux-amd64`. It is 10,125,846 bytes. The [official asset metadata](https://api.github.com/repos/bazel-contrib/buildtools/releases/assets/684766749) and the downloaded executable agree on SHA-256 `470844069d710d0b7740e55007071c63e4d00be89a833dce5d1a91790e84dc28`. The embedded version and SCM revision agree with the release tag and [source commit `82285db8e1af42013d863701e44735b1e07bdefe`](https://github.com/bazel-contrib/buildtools/tree/82285db8e1af42013d863701e44735b1e07bdefe). The original `bazelbuild/buildtools` repository redirects to `bazel-contrib/buildtools`.

Buildifier is provided by the Bazel Buildtools contributors under [Apache License 2.0](https://github.com/bazel-contrib/buildtools/blob/82285db8e1af42013d863701e44735b1e07bdefe/LICENSE). Keep the [publisher's binary](https://github.com/bazel-contrib/buildtools/releases/download/v10.2.0/buildifier-linux-amd64) outside the repository. The adapter uses Python's standard library, Bubblewrap and util-linux `prlimit`. It verifies and copies the exact release into a read-only child namespace with an empty network namespace and a cleared environment. The 16 KiB source goes through stdin. Buildifier uses its `BUILD` parser in stdin format mode, with config and lint disabled. The child has no Bazel executable, repository mount or usable host home, and interprets `load()` and rule calls as syntax for formatting. The adapter refuses Buildifier control markers inside the scoped fixture.

The advisory review covers the issued Buildifier coordinates, compiled Go 1.27.1 and the two build-info dependencies. The Go standard-library matches concern network protocols, HTML templates, trust stores and Windows filesystem behavior. The bounded Linux stdin formatting path uses none of those interfaces. Keep that restriction in place.

```sh
python3 -I -S -B tools/buildifier-format-check/check.py \
  --buildifier "$F1_BUILDIFIER" --workspace "$AUTHORIZED_FIXTURES" --build-file BUILD
python3 -I -S -B scripts/probe_buildifier_format_check.py "$F1_BUILDIFIER"
```
