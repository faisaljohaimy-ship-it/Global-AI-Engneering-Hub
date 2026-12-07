# mdformat CommonMark contract

This check formats one bounded synthetic Markdown string as CommonMark with
the reviewed mdformat profile. The contract contains a `markdown` string and
the expected canonical `expected_sha256`. The worker reports whether the
input is already canonical and whether the formatted digest matches.

```sh
python3 -I -B tools/mdformat-commonmark-contract/check.py --wheels "$wheelhouse" --workspace "$fixture_root" --contract fixture.json
python3 -I -B scripts/probe_mdformat_commonmark_contract.py "$wheelhouse"
```

A match exits 0, formatting drift or a digest mismatch exits 1 and refused
or invalid inputs exit 2. The worker starts with isolated networking and
fixed Python/wheel imports. The input is read without following links and
the formatter uses the fixed CommonMark configuration with no extension or
code formatter loaded. The source files and code-fence contents stay inert.

The wheel closure pins mdformat 1.0.0, markdown-it-py 4.3.0 and mdurl 0.1.2.
Their published licenses are MIT. Package member comparisons and the
runtime digests are recorded in the qualification.
[mdformat release](https://pypi.org/project/mdformat/1.0.0/)
