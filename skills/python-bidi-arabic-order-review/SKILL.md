---
name: python-bidi-arabic-order-review
description: Verify mixed Arabic, digit and English BiDi code point ordering with a fixed pure Python backend.
---

Use this skill when an explicit audit names Arabic BiDi ordering. Example requests include “Audit Arabic BiDi ordering in this repository” and “افحص ترتيب اتجاه النص العربي باستخدام BiDi في هذا المستودع”.

Use `tools/arabic-bidi-order-contract/check.py` with the reviewed wheel and a small synthetic single-line text fixture. Specify logical text, the base direction and the expected visual code point order. Report the direction, the observed code points and the verdict. Do not include private text.

This checks the reviewed Python BiDi V5 ordering and mirroring behavior. Grapheme segmentation, shaping, fonts, actual screen rendering and security decisions about Unicode text are outside this fixture's scope. Use the separate grapheme skill for boundary checks.
