# python-dotenv stream contract

The fixture uses the official python-dotenv 1.2.4 BSD-3-Clause wheel from
theskumar/python-dotenv. The launcher pins the wheel and its local CPython
runtime. The worker parses a fixed stream twice using `dotenv_values` with
interpolation disabled and enabled.

```sh
/usr/bin/python3.13 -I -B tools/dotenv-stream-contract/check.py --wheels /approved/wheels
```

Choose `--expect-reference expanded` and `--expect-bare null` for the
reviewed expectations. The alternative values `literal` and `empty` allow
controlled mismatch tests. Exit 0 means a match, 1 means a mismatch, and
2 means the artifact or runtime was refused.

The launcher mounts the pinned runtime and wheel read-only, remounts
the private root read-only, and clears the environment. The worker verifies
the root mount and expects only a private loopback interface. The pinned
library is imported before the Python audit hook starts. During parsing,
the hook rejects file opens, environment mutation, process creation, and
sockets. The input is a fixed synthetic StringIO stream.

Replay with
`/usr/bin/python3.13 -I -B scripts/probe_dotenv_stream_contract.py /approved/wheels`.
