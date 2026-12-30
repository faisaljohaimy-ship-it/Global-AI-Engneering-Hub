# Static Python project metadata

`check.py --input PATH --wheels DIRECTORY` checks a bounded, explicitly supplied
`pyproject.toml` using [PyPA pyproject-metadata 0.12.1](https://github.com/pypa/pyproject-metadata/tree/737644a1482a750ce8a38927b69bbbe07d4e8b65)
(MIT, Filipe Laíns) and [packaging 26.4](https://github.com/pypa/packaging/tree/19a13d0652ab358ac6be3f069a7fb2f1b304ac73)
(Apache-2.0 or BSD-2-Clause). The wheel digests are in `requirements.lock`.

Provide the exact local wheels and the reviewed Python 3.13 interpreter.
F1's Governor runs the module read-only without networking, project imports,
build backends, hooks, or dependency resolution. The check accepts inline
project metadata. Dynamic fields and metadata references to other files are
outside its scope. Conversion must produce valid extra names and reserved script
groups must use their dedicated tables. Metadata validation warnings fail the
check. It returns `0` for valid, `1` for invalid or out-of-scope
metadata, and `2` when it cannot establish the bounded execution.
