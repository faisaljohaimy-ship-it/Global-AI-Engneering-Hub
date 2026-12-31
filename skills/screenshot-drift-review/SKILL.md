---
name: screenshot-drift-review
description: Compare a baseline and a current browser screenshot against an explicit pixel budget. Use for visual regression or screenshot drift in an authorized local application.
---

1. Choose the approved baseline and the local view to compare. Capture both with the same Chromium version, viewport, device scale, fonts, locale, and deterministic synthetic state. Disable animations and wait for resources. Use an isolated profile with no signed-in accounts.
2. Run the local comparison with the reviewed Pixelmatch and pngjs packages installed outside the checkout. Supply two bounded PNGs beneath the same authorized directory and a maximum changed-pixel count from the acceptance criteria.

   ```sh
   node tools/pixelmatch/diff.mjs TOOL_INSTALL_ROOT IMAGE_WORKSPACE baseline.png current.png 0
   ```

3. Interpret exit 0 as within budget, exit 1 as pixel drift above budget, and exit 2 as an unusable comparison. Report the changed-pixel count, image dimensions, browser version, and source revision for the baseline. Inspect an intentional visual change before replacing its baseline.
4. Repeat the isolated Chromium fixture with `node scripts/probe_screenshot_drift.cjs PLAYWRIGHT_INSTALL_ROOT CHROMIUM_EXECUTABLE TOOL_INSTALL_ROOT`. Keep screenshots containing private or account data out of the evidence.

Pixel comparison uses [Mapbox Pixelmatch 8.0.0](https://github.com/mapbox/pixelmatch/releases/tag/v8.0.0). Keep device and browser comparisons separate from baselines made in Chromium.
