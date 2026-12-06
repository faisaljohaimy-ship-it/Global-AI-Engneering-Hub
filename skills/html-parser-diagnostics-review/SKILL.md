---
name: html-parser-diagnostics-review
description: Review one rendered HTML source document for WHATWG parser diagnostics such as duplicate attributes. Use for an explicit static HTML parse check.
---

1. Choose one authorized HTML document, such as a synthetic server-rendered fixture. Keep private data and browser profiles outside the input.
2. Run `node tools/parse5-html-syntax/check.mjs TOOL_INSTALL_ROOT WORKSPACE RELATIVE_FILE.html`. The gate parses the provided source in a read-only offline sandbox and records parser diagnostics with line and column information.
3. Treat exit 0 as no reported parser errors, exit 1 as diagnosed parser recovery, and exit 2 as unavailable. Report the parse5 version, source revision, and relevant diagnostics. Use browser and accessibility checks when the request concerns rendered behavior.
4. Replay the positive and deliberately duplicated attribute cases with `node scripts/probe_parse5_html_syntax.mjs TOOL_INSTALL_ROOT`. Markup scripts stay inert.
