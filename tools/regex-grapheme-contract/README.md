# Unicode grapheme boundary contract

This fixture uses regex 2026.12.2 from mrabarnett/mrab-regex. Upstream provides
Apache-2.0 licensing for its additions and identifies the original CNRI Python
1.6 licensed work in its LICENSE.txt. The checker pins the official PyPI
Linux CPython 3.13 x86-64 wheel and the imported native extension.

Standard input is one UTF-8 JSON object with `text` and
`expected_boundaries`. Provide sorted, unique positive endpoints measured
in Unicode code points. The last endpoint is the number of code points.
Use an empty array for empty text. The tool returns the detected endpoints
without echoing the text.

```sh
wheel=/approved/wheels/regex-2026.12.2-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl
python3 tools/regex-grapheme-contract/check.py --wheel "$wheel" <<'JSON'
{"text":"e\u0301X","expected_boundaries":[2,3]}
JSON
```

Use the exact wheel name from the reviewed PyPI release. Exit 0 is a match,
1 is a boundary disagreement, and 2 is a refused input or runtime. Run
`python3 scripts/probe_regex_grapheme_contract.py /path/to/reviewed-wheel.whl`
with the approved wheel filename.

The checker uses Bubblewrap with a private network and temporary directory.
It mounts read-only CPython, libraries and four reviewed module files. It never
accepts a user-defined regex or loads selected text as code. The test covers
grapheme boundaries for combining marks, Arabic diacritics, emoji joins,
regional indicators and line endings under the pinned library's Unicode
version.
