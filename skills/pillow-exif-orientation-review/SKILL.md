---
name: pillow-exif-orientation-review
description: Check whether a synthetic JPEG has the expected dimensions and corner order after Pillow applies EXIF orientation.
license: MIT
---

1. Supply an authorized synthetic JSON fixture. `size` and `expected_size` each contain two integer axes from 16 to 128. `orientation` is an integer from 1 to 8. `expected_corners` lists `red`, `green`, `blue`, and `yellow` once each in top-left, top-right, bottom-left, bottom-right order.
2. Verify the reviewed Pillow wheel and its JPEG native closure. In a read-only environment without networking, run the pinned Python using `-I -B tools/pillow-exif-orientation/check.py WORKSPACE FIXTURE_JSON`. The checker generates and reads the entire JPEG in memory.
3. Report the resulting dimensions and corner order, along with the orientation tag remaining after correction. Exit 0 confirms the expected geometry, exit 1 reports a mismatch, and exit 2 reports invalid input or unavailable reviewed execution. This procedure covers generated fixtures only.
