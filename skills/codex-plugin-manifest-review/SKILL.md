---
name: codex-plugin-manifest-review
description: Review a local Codex or Agent Plugins manifest and its package-relative resources without loading the plugin. Use for explicit manifest structure or path reviews of plugin.json, including مراجعة ملف تعريف إضافة كودكس.
---

# Codex plugin manifest review

Work from the authorized directory containing the package. Invoke the approved local checker with the explicitly requested package directory.

```sh
python3 /path/to/f1/tools/openai-codex-plugin-manifest-preflight/validate_plugin_manifest.py -- path/to/plugin
```

Review the reported layout, active OpenAI settings source, checked paths, and any of the reported issues. The checker covers portable Agent Plugins 1.0.0 identity, the Codex compatibility layout, and selected local resource-reference fields. A result describes this preflight only. Installation, publishing, hooks, MCP connections, and engine compatibility need separate evidence and authorization. Do not launch the package, inspect referenced secret configuration, or change its manifest unless the owner has requested those actions separately.
