---
name: font-unicode-coverage-review
description: Check whether an authorized TrueType font maps explicit Unicode code points. Use for a focused font cmap coverage check before a browser or accessibility review.
---

1. Select one reviewed local TrueType font and the Unicode scalars required by the content. Include representative letters, numbers, and marks from the intended language.
2. Run `python3 tools/fonttools-unicode-cmap/check.py --wheel WHEEL --workspace WORKSPACE --font FONT.ttf --require U+0627 --require U+0644`. The sandbox reads the Unicode cmap using the reviewed fontTools parser subset for formats 4 and 12.
3. Report the exact Unicode values checked and missing, the source font revision, and the tool version. Exit 0 means all requested values have a nonzero mapped glyph, exit 1 lists missing mappings, and exit 2 refuses an unusable input.
4. Run the synthetic check with `python3 scripts/probe_font_unicode_coverage.py WHEEL`. Verify Arabic shaping, fallback, and rendering in a browser when those behaviors are part of the request.
