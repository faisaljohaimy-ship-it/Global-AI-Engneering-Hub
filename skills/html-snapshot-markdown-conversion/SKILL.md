---
name: html-snapshot-markdown-conversion
description: Convert a previously reviewed local HTML snapshot into Markdown for offline reading. Use for an explicit HTML-to-Markdown conversion of authorized source.
---

1. Select one reviewed local UTF-8 HTML snapshot in the authorized workspace. Keep its original path, revision, and source evidence with the conversion.
2. Run `python3 tools/markitdown-html-snapshot/check.py --workspace WORKSPACE --source SNAPSHOT.html --tool-root TOOL_INSTALL_ROOT`. This local component keeps text, headings, and lists, removes script and style elements, and drops link and image destinations.
3. Exit 0 includes converted Markdown, exit 1 means the accepted source yielded no Markdown, and exit 2 means the input or setup was refused. Review converted text before using it in an offline search or passing it to a model. Use the original HTML when source fidelity is needed.
4. Replay the synthetic Arabic, empty, and invalid UTF-8 checks with `python3 scripts/probe_markitdown_html_snapshot.py TOOL_INSTALL_ROOT`.
