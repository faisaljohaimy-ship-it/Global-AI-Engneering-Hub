# Offline JSON Pointer reference check

Check one [RFC 6901 string pointer](https://www.rfc-editor.org/rfc/rfc6901.html) against the adapter's built-in synthetic document. Provide a UTF-8 JSON fixture directly under an approved directory. The fixture may contain 2,048 bytes and the pointer may contain 256 UTF-8 bytes and 16 separators. The checker reads the pointer and its expected resolution. The target document is fixed in the worker.

```json
{"pointer":"/a~1b/~0label/1","expected":{"outcome":"resolved","value":"second"}}
```

Use `resolved` with the expected JSON value, `unresolved` for a nonexistent target such as an out-of-bounds array index, or `invalid-pointer` for an invalid string representation such as `/bad~2escape`. The empty string addresses the root, `/` addresses the empty object key, and `~1` and `~0` address literal slashes and tildes. URI fragments are outside the string profile. A dash token in an array is unresolved for this read-only check. A dash object key can resolve normally. Explicit `null` is a resolved value.

Use the [official jsonpointer 3.12 wheel](https://pypi.org/project/jsonpointer/3.12/), SHA-256 `89f391335ee2719ae72149e1bf30a4d4c7c5d92f15a3f53faa8d20cc7c6c7f19`. Its module and BSD-3-Clause license match the official source distribution and [revision `54039218ed8d18e5125742cd0d87e429910333d3`](https://github.com/stefankoegl/python-json-pointer/tree/54039218ed8d18e5125742cd0d87e429910333d3). The package has no third-party runtime dependencies. The adapter verifies the wheel and six exact Debian CPython runtime files and uses the standard library read-only in a network-isolated Bubblewrap child.

```sh
python3 -I -S -B tools/jsonpointer-reference-check/check.py --workspace "$AUTHORIZED_FIXTURES" --wheels "$WHEELS" pointer.json
python3 -I -S -B scripts/probe_jsonpointer_reference_check.py --wheels "$WHEELS"
```

Exit 0 means the observed value or outcome matches. Exit 1 returns the observed resolution for a mismatch. Exit 2 indicates refused input or an unavailable reviewed runtime. The fixture and target document remain unchanged.
