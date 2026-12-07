---
name: png-alpha-dimension-review
description: Check a bounded RGBA PNG against expected pixel dimensions, visible art, and a transparent background. Use for an explicit local PNG asset export check.
---

1. Choose one authorized 8-bit RGBA PNG and record the expected pixel width and height for the asset slot. The local contract covers noninterlaced images up to 1024 pixels per side.
2. Run `python3 tools/lodepng-alpha-contract/check.py --binary DECODER --workspace WORKSPACE --image ASSET.png --width WIDTH --height HEIGHT`. The dedicated offline PNG decoder counts actual fully transparent and visible pixels.
3. Exit 0 meets both size and alpha conditions, exit 1 identifies the mismatched condition, and exit 2 refuses unsupported, out-of-bounds, or malformed input. Report the asset revision and observed measurements.
4. Replay the positive and negative cases with `python3 scripts/probe_png_alpha_dimension.py DECODER`. Evaluate browser layout and detailed visual appearance separately when requested.
