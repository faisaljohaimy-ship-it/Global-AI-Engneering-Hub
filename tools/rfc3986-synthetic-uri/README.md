# RFC 3986 synthetic URI normalization

Use this offline checker to compare one approved URI fixture with an expected normalized string. The pinned RFC3986 library lowercases the scheme and host, uppercases percent escapes, and removes literal dot segments from paths. Escaped delimiters stay encoded and query order and repeated parameters stay intact. Match and mismatch reports contain the computed URI for the synthetic input.

Supply one UTF-8 JSON fixture with the marker `f1-rfc3986-uri-v1` and fields `uri` and `expected_normalized`. Accepted URLs use `http` or `https` with only `fixture.example` or `fixture.invalid`, a length limit of 240 printable ASCII characters, and no user information or port. URI syntax normalization does not grant network access or authorize any URL. Use generated fixture data only.

```json
{
  "synthetic_fixture": "f1-rfc3986-uri-v1",
  "uri": "HTTPS://Fixture.Example/a/./b/../c%2f?q=%3a",
  "expected_normalized": "https://fixture.example/a/c%2F?q=%3A"
}
```

Use the exact official wheel from the pinned requirements on reviewed Debian CPython 3.13.5 under x86-64 Linux with Bubblewrap. The launcher fingerprints both the wheel and interpreter. It reads one fixture from the approved directory and passes its bytes to a network-isolated worker. Exit 0 matches, exit 1 indicates a normalization mismatch and exit 2 refuses an invalid or out-of-scope input or an unavailable sandbox.

```sh
/usr/bin/python3.13 -I -B tools/rfc3986-synthetic-uri/check.py \
  --wheels /approved/wheels --workspace /approved/fixtures --fixture selected.json
/usr/bin/python3.13 -I -B scripts/probe_rfc3986_synthetic_uri.py --wheels /approved/wheels
```

The published package implements URI parsing and normalization. It ships no required dependencies. The optional IDNA extra lies outside this ASCII fixture. Keep the publisher's Apache-2.0 notice with the wheel. [Official release](https://pypi.org/project/rfc3986/2.0.0/) · [Pinned upstream license](https://github.com/python-hyper/rfc3986/blob/7a64092490c1b3c4f354b9b14d060fa758d66848/LICENSE) · [RFC 3986 normalization](https://www.rfc-editor.org/rfc/rfc3986#section-6.2.2)
