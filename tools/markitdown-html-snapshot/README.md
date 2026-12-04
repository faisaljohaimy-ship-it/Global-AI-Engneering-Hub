# MarkItDown HTML snapshot converter

[Microsoft MarkItDown 0.1.10](https://github.com/microsoft/markitdown/releases/tag/v0.1.10) is MIT licensed. The four HTML converter modules used here match signed publisher source commit `06dd724d5ea980f03a25de87a02f5d25c68addd3` byte for byte. Keep the [upstream MIT notice](https://github.com/microsoft/markitdown/blob/06dd724d5ea980f03a25de87a02f5d25c68addd3/LICENSE) with the tool installation.

Download the exact five wheel files and the license listed in [the artifact manifest](wheel-pins.json) into a private tool directory. The checker accepts only these named files, verifies each byte stream against its SHA-256 pin, then stages verified copies in a fresh private directory. It extracts exactly four upstream HTML modules from the verified MarkItDown wheel and imports approved dependency wheels from fixed paths. Python runs in isolated mode with site initialization disabled. No package installation, plugin loading, other converter, or model is required.

```sh
python3 tools/markitdown-html-snapshot/check.py --tool-root "$TOOL_INSTALL_ROOT" \
  --workspace "$WORKSPACE" --source snapshot.html
python3 scripts/probe_markitdown_html_snapshot.py "$TOOL_INSTALL_ROOT"
```

Run on Linux with Python 3.11 or later and Bubblewrap. The tool reads one authorized UTF-8 HTML file up to 128 KiB and returns JSON with up to 256 KiB of converted Markdown. The converter retains headings, lists, and text, drops link and image destinations from markup, and omits script and style elements. The sandbox receives the source through standard input without project or network access. Treat the converted document as untrusted text, and keep the original HTML when exact source fidelity is needed.
