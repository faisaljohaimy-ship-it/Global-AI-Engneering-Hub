# DOCX heading and header contract

Generate one small Word document in memory and verify that its stored paragraph styles preserve the expected heading hierarchy. If present, check that the primary section header links to an internal header part and retains its text.

## Input and replay

Choose one synthetic UTF-8 JSON fixture directly under the approved workspace. It can contain 1–10 paragraphs, printable strings up to 120 characters, a heading level from 1 to 3 or level 0 for body text, and an optional printable header. The entire fixture is at most 8192 bytes. Express the expected semantic heading sequence and whether the primary header is present.

```json
{"paragraphs":[{"text":"Release notes","level":1}],"header":"Test","expected":{"heading_levels":[1],"primary_header":true}}
```

Obtain the three exact Linux x86_64 CPython 3.12 wheels listed in [requirements.lock](requirements.lock) and save them to an approved artifact directory. The verifier checks the artifact hashes and the reviewed CPython executable before launch. Bubblewrap and `prlimit` are required on the Linux host.

```sh
python3 -I -B tools/docx-structure-contract/check.py --workspace "$AUTHORIZED_FIXTURES" \
  --fixture headings.json --wheelhouse "$F1_DOCX_WHEELHOUSE"
python3 -I -B scripts/probe_docx_structure_contract.py --wheelhouse "$F1_DOCX_WHEELHOUSE"
```

Exit 0 means the stored structure matched. Exit 1 means heading order or header presence differed from the expectation. Exit 2 means a fixture, artifact, runtime, or round-trip invariant failed. The report contains ruling fields and heading levels. The document and its text stay in memory, and fixture files remain unchanged.

## Publisher and boundary

The verifier uses the exact python-docx 1.2.0 PyPI wheel and the publisher's built-in blank template, pinned to `e45454602b53e8e572b179ccf1c91093ec9f4ed7`. Steve Canny and python-docx contributors distribute the library under MIT. Its pinned dependencies are lxml (BSD-3-Clause for etree, with separately licensed bundled libraries) and typing-extensions (PSF-2.0). [python-docx publisher wheel](https://pypi.org/project/python-docx/1.2.0/#files) · [python-docx license](https://github.com/python-openxml/python-docx/blob/e45454602b53e8e572b179ccf1c91093ec9f4ed7/LICENSE) · [lxml license inventory](https://github.com/lxml/lxml/blob/a5004e9b37769ef8d57671de3743f87ef8a5d59c/LICENSES.txt) · [typing-extensions license](https://github.com/python/typing_extensions/blob/f29cd28d8ed7642cafb1d18daf5aa41be6a5c0aa/LICENSE)

The sandbox receives only the normalized input bytes, verified wheel set and reviewed support runtime. The fixtures contain text and checked data fields. The process constructs the package internally and evaluates it within a separate network namespace and resource limits. The acceptance scope covers synthetic semantic structure.
