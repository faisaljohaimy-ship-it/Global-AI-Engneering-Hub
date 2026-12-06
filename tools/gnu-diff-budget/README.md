# GNU diff line budget

This local check compares two authorized UTF-8 text snapshots. It reports counts without writing changes or emitting either text. Limits are 64 KiB and 2,048 lines per input, with no symlink traversal.

Use the Debian trixie amd64 build of [GNU Diffutils 3.10](https://tracker.debian.org/pkg/diffutils) and glibc `2.41-12+deb13u5`. Verify the package hashes against the Debian archive-keyring signed package index and extract the specified files into a private runtime directory. No package installer is needed.

| Debian package | SHA-256 | Runtime member |
| --- | --- | --- |
| `diffutils_3.10-4_amd64.deb` | `d3412669f7ae53ba895c3a509620ea7494ec1a36faa204c5215442ced381a479` | `usr/bin/diff` |
| `libc6_2.41-12+deb13u5_amd64.deb` | `b59b0625cd1a791375d40dab23a4d5d3d0641e3d0a773501becdc3725b7f99cf` | `usr/lib/x86_64-linux-gnu/libc.so.6` and `usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2` |

GNU diff is GPL-3.0-or-later and glibc carries LGPL and component-specific terms. Consult the Debian package copyright files for attribution. The adapter contains no upstream binaries. The Debian diffutils source-package advisory [CVE-2026-53910](https://security-tracker.debian.org/tracker/CVE-2026-53910) affects the separate `diff3` executable, which is absent from the mounted runtime.

The checker verifies every native runtime file and uses Bubblewrap to mount only the reviewed binaries and copies of the two approved snapshots, with all namespaces unshared. GNU diff operates with fixed arguments and a five-second limit. Replay the synthetic acceptance cases with:

```sh
python3 -I -B scripts/probe_text_diff_budget.py "$F1_DIFF_RUNTIME"
```
