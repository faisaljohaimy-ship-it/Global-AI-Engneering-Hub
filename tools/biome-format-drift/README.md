# Biome formatting drift gate

The gate uses [Biome 2.6.10](https://github.com/biomejs/biome/releases/tag/%40biomejs%2Fbiome%402.6.10), signed upstream source commit `2bd04a2562b4930613dfdf6e394454fb67619f7a`. Biome contributors publish it under MIT or Apache-2.0. The tool remains installed outside the checkout under its upstream terms. No publisher code is copied into this integration.

Use the official Linux x86-64 `biome-linux-x64` release binary with SHA-256 `9a81ccc455f1705939cd3220f8b5bc77cd726e2ab81cb7e9e60ecf1b1421bfc6`. The equivalent file from the [platform npm archive](https://registry.npmjs.org/@biomejs/cli-linux-x64/-/cli-linux-x64-2.6.10.tgz) has the same SHA-256. That archive has integrity `sha512-GcVJ9SJjWBMQUgwn+VQwEzN5mlKk/XQRlK+Bunu25FohZOtr9wtygIKQSS+9ChWoauUbN/4Y/nFTltng5XghRA==` and contains no npm runtime dependencies or install scripts. Retain the [publisher license notices](https://github.com/biomejs/biome/tree/2bd04a2562b4930613dfdf6e394454fb67619f7a).

```sh
python3 tools/biome-format-drift/check.py --binary "$BIOME" --workspace "$WORKSPACE" --source assets/style.css
python3 scripts/probe_biome_format_drift.py "$BIOME"
```

Bubblewrap supplies an empty working directory, read-only system dependencies, and no network. The tool reads one regular UTF-8 source file up to 256 KiB. It sets two-space indentation and LF endings with EditorConfig disabled. It emits a JSON result without storing source text or running package code. Exit 0 matches, exit 1 indicates drift, and exit 2 indicates an unusable comparison.
