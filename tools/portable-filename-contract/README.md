# Portable filename contract

This fixture uses official pathvalidate 3.3.1 from thombashi/pathvalidate
under the MIT license. Use the exact PyPI wheel pinned in the checker and run
with the reviewed local CPython 3.13 executable. There are no mandatory
package dependencies.

The tool classifies between 1 and 24 candidate basenames within the fixed
120-byte UTF-8 validation cap. The policy rejects dot segments and Windows
device aliases with the standard library's `ntpath.isreserved` check in
addition to pathvalidate's universal filename check. The `expected_valid` field contains one
Boolean per name. The `expected_unique` field describes whether accepted
names remain unique after Unicode NFC normalization and case folding. Invalid
names are excluded from this collision check.

```sh
/usr/bin/python3.13 -I -B tools/portable-filename-contract/check.py \
  --wheel /approved/wheels/pathvalidate-3.3.1-py3-none-any.whl <<'JSON'
{"names":["تقرير.md","COM1.txt"],"expected_valid":[true,false],"expected_unique":true}
JSON
```

Exit 0 means the contract matched, 1 means a verdict differed, and 2 means
the tool refused the input or reviewed runtime. Replay synthetic checks
with `scripts/probe_portable_filename_contract.py` and the pinned wheel.

The checker uses F1's existing Governor in strict read-only mode and refuses
execution when its filesystem or network isolation is unavailable. Only a
temporary snapshot of the approved worker, wheel and request is passed to
the sandbox. The names are data and never used for filesystem access.
Policy checks do not establish equivalence on every target filesystem.
