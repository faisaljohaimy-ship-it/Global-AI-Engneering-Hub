# Pygments JSON highlight contract

Provide a local synthetic JSON contract containing a `document` string of up to
8 KiB and an integer `expected_properties`. The check validates standard JSON,
counts its property-name tokens with the fixed Pygments JSON lexer and verifies
that the formatted span text preserves the original characters. Its report
contains counts and a fragment digest. A match exits 0, a count mismatch exits 1
and an invalid contract or unreviewed runtime exits 2.

```sh
python3 -I -B tools/pygments-json-highlight/check.py --wheel "$wheel" --workspace "$fixture_root" --contract fixture.json
```

Run the synthetic acceptance cases with
`python3 -I -B scripts/probe_pygments_json_highlight.py "$wheel"`.
The worker shares the reviewed CPython runtime and reads the pinned pure-Python
wheel and supplied contract under Bubblewrap with an isolated network namespace.

Pygments 2.21.0 is distributed under BSD-2-Clause. The PyPI wheel SHA-256
is `2363c69b61c4a97c838da3b130dcd6468f4848992b21a82f2a63ec34377137d9`.
All 343 package members matched the source at the publisher's release commit.
[Publisher source](https://github.com/pygments/pygments/tree/a43b45dcf081b6010c6ab4428f149f7f6d2499c4) · [Release](https://pypi.org/project/Pygments/2.21.0/)
