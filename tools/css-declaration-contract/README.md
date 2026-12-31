# CSS declaration contract

This fixture uses tinycss2 1.5.1 and webencodings 0.6.1 under BSD-3-Clause.
Get the reviewed wheels from the official PyPI publisher listings and compare
the SHA-256 digests in the checker. Both package and license contents were
compared with the publisher's exact tagged source.

Supply a UTF-8 JSON object with a short `css` string and an ordered
`expected` array on standard input. Every row contains a `name`, `value`,
and Boolean `important`. Names for ordinary properties use lowercase.
Names for custom properties preserve their exact case. Values are token
serialization with leading and trailing whitespace removed. Duplicate
declarations preserve source order.

```sh
python3 tools/css-declaration-contract/check.py --wheels /path/to/reviewed-wheels <<'JSON'
{"css":"direction: rtl;","expected":[{"name":"direction","value":"rtl","important":false}]}
JSON
```

Exit 0 means declarations matched, 1 means the literal declarations parsed
and differed, and 2 means the contract or runtime failed validation.
Replay synthetic cases with `python3 scripts/probe_tinycss2_declaration.py
/path/to/reviewed-wheels`.

The worker sees only the reviewed CPython executable, read-only system
libraries, two wheel snapshots, and the validated input. It has a private
network namespace and temporary directory. This Linux fixture verifies that
tokens and declaration flags survive as expected within its literal subset.
Full stylesheet syntax, computed styles, property semantics, and device
rendering are outside its scope.
