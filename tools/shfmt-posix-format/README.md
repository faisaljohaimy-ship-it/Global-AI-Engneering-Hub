# Offline POSIX shell formatting

Use the exact [official shfmt v3.15.0](https://github.com/mvdan/sh/releases/tag/v3.15.0) Linux amd64 release asset with SHA-256 `f2492d84c0608cccadabf7b1f94f0b669352f17c5d19ecac5f1418b6835f5e41`. The signed tag resolves to `967d10da4ad3279b595dfe8cb514839b2c443314`. The artifact's embedded build information names the same revision. The [source license](https://github.com/mvdan/sh/blob/967d10da4ad3279b595dfe8cb514839b2c443314/LICENSE) is BSD-3-Clause.

The checker retains the verified binary in a private file descriptor. Bubblewrap copies those bytes to a read-only mount and starts shfmt in an isolated filesystem with a cleared environment and no network. The only invocation is shfmt on stdin with `-ln posix -i 2`, which selects explicit formatting options and disables EditorConfig lookup. The report contains status and byte counts. Input files stay untouched, and shell execution and user-supplied flags are outside the operation.

The environment needs Python 3, Linux user namespaces, Bubblewrap, and util-linux `prlimit`. The child has a wall-clock timeout, CPU limit, and bounded output file. Test the exact binary with:

```sh
python3 -I -B scripts/probe_shfmt_posix_format.py "$F1_SHFMT"
```
