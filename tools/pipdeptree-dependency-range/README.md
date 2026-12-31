# Offline Python dependency range

This adapter generates two regular `.dist-info/METADATA` files from a bounded contract. It calls pipdeptree's published entry point with the single staged metadata directory and `--warn fail`. The child mounts only the staged metadata, reviewed wheels, Debian CPython standard library and the pinned interpreter and loader libraries in an empty network namespace.

| Runtime artifact | SHA-256 |
| --- | --- |
| [pipdeptree 3.1.1](https://pypi.org/project/pipdeptree/3.1.1/) wheel (MIT) | `1873ba077ae8faf656257357dbe88b9e09f85d63891355b48b93600ab819f479` |
| [packaging 26.4](https://pypi.org/project/packaging/26.4/) wheel (Apache-2.0 OR BSD-2-Clause) | `81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2` |

Store the wheels under their original filenames in a private directory. The reviewed host runtime is Debian amd64 Python `3.13.5-2+deb13u5`, glibc `2.41-12+deb13u4`, zlib `1:1.3.dfsg+really1.3.1-1+deb13u1`, and Expat `2.9.0-1~deb13u1`. The check binds their executable and loaded library bytes to exact digests. The tested request analyzes two synthetic distributions, with no installed project packages available to the child.

```sh
python3 -I -B scripts/probe_pipdeptree_dependency_range.py "$F1_PIPDEPTREE_WHEELS"
```
