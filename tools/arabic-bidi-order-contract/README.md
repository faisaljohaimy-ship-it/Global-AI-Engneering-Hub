# Arabic BiDi code point order

Use this fixture to verify the ordering of a small synthetic single line containing Arabic letters, Arabic-Indic digits, ASCII letters, ASCII digits, and selected ASCII punctuation. Supply the base direction `L` or `R` and the expected visual code point sequence as Unicode text. Input is explicitly marked synthetic. Formatting controls, join controls, combining marks, markup and multiline text are outside the admitted profile.

```json
{
  "synthetic_fixture": "f1-arabic-bidi-order-v1",
  "logical_text": "Report العربية 123",
  "base_direction": "L",
  "expected_visual": "Report 123 ةيبرعلا"
}
```

The worker uses the publisher's original pure Python `bidi.algorithm` implementation, which upstream describes as V5, and CPython 3.13's Unicode database 15.1.0. It compares code point sequences and outputs integer code points. The result says nothing about modern BiDi formatting controls, shaping, grapheme boundaries, browser or font rendering. Arabic letters in visual code point order can still be reordered by a display system.

The launcher verifies the official Python BiDi 0.6.12 wheel and stages only the unmodified `bidi/algorithm.py` and `bidi/mirror.py` in a fresh loopback-only Bubblewrap network namespace. The upstream top-level initializer and Rust backend stay outside the worker. Use the exact reviewed Linux x86-64 wheel with Debian CPython 3.13.5. Keep the LGPL-3.0-or-later license, original license notices and authors when reusing the official package. The repository ships the local fixture adapter only. [Pinned upstream source](https://github.com/MeirKriheli/python-bidi/tree/6f301fc339e883d4cb2d2cd6c7fe0d68ab480e5d)

```sh
wheel=/approved/wheels/python_bidi-0.6.12-cp313-cp313-manylinux_2_17_x86_64.manylinux2014_x86_64.whl
/usr/bin/python3.13 -I -S -B tools/arabic-bidi-order-contract/check.py --wheel "$wheel" < fixture.json
/usr/bin/python3.13 -I -S -B scripts/probe_arabic_bidi_order_contract.py --wheel "$wheel"
```

Exit 0 means the order matched, exit 1 means the observed order differed and exit 2 means the input or runtime was refused.
