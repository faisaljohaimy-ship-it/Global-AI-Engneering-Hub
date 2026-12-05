---
name: css-browser-prefix-review
description: Verify that CSS emitted for an explicit browser target contains a required vendor-prefixed property. Use for a targeted CSS compatibility review.
---

1. Identify the authorized stylesheet, the browser and exact version in the requirement, and the property the output should contain. Use the same compatibility assumptions as the project before relying on the comparison.
2. Run `python3 tools/autoprefixer-target-review/check.py --tool-root TOOL_INSTALL_ROOT --workspace WORKSPACE --source FILE.css --target 'safari 13' --require-property=-webkit-appearance`. The read-only process uses one reviewed Autoprefixer instance. It ignores project configuration, assets, and custom PostCSS plugins.
3. Record the requested target, declaration count, source revision, and Autoprefixer version. Exit 0 meets the property contract, exit 1 means the requested property is missing, and exit 2 means the input or setup was unusable.
4. Replay the fixed positive and negative cases with `python3 scripts/probe_css_browser_prefix.py TOOL_INSTALL_ROOT`. This checks generated CSS. Verify actual device behavior separately if it matters.
