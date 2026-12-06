# Difftastic JavaScript structural comparison

Place the authorized synthetic pair `before.js` and `after.js` directly under one approved directory. Each fixture must be UTF-8, without NUL bytes, and 1 to 4,096 bytes. Difftastic compares the JavaScript syntax trees. The report contains the structural differences Difftastic reports as a chunk count and 1-based line numbers. The sandbox treats the source as read-only text.

Exit 0 reports `identical` for byte-identical files or `no-syntax-difference-reported` when Difftastic reports no syntax delta for a changed pair. The adapter uses a fixed parser reference where Difftastic would otherwise short-circuit equal input text before parsing. Exit 1 reports `structural-change` when Difftastic reports a change, including changes to string literal content. Exit 2 covers refused input, unavailable runtime or a Difftastic fallback to line comparison.

The replay includes a line break immediately after `return`. That edit can change what the JavaScript function returns, and Difftastic reports no syntax difference in this fixture. The replay also yields `identical` for two copies of a fixture whose missing closing brace the parser recovers. Interpret `identical` as byte equality after the native comparison accepts its input mode. Use separate checks for complete JavaScript syntax validation and runtime behavior.

Use the [official Difftastic 0.72.0 Linux x86-64 musl release](https://github.com/Wilfred/difftastic/releases/tag/0.72.0). Verify archive SHA-256 `27b9c1fe038a95682eed241265a3cacb781227730f106104b617e10067d38ff4` before extracting its single `difft` member. The static binary SHA-256 is `bfdc094b9ec7e858bb7d314f9f1b56b9e828ff3025e4cd801fdd52d3b30bff5a`. The [tagged source revision `6201bc988aba1f5fc49cd0799461fba2aed5e0cf`](https://github.com/Wilfred/difftastic/tree/6201bc988aba1f5fc49cd0799461fba2aed5e0cf) matches the revision prefix embedded in the release binary. The upstream project is by Wilfred Hughes and contributors and uses the [MIT license](https://github.com/Wilfred/difftastic/blob/6201bc988aba1f5fc49cd0799461fba2aed5e0cf/LICENSE).

The wrapper verifies the exact native artifact, uses fixed arguments and copies only the two fixture byte streams into a read-only, network-isolated Bubblewrap child. The child has no Git executable, repository mount or user configuration. Its JSON format is pinned to the reviewed version. The wrapper reports positions and suppresses source fragments from the native output.

```sh
python3 -I -S -B tools/difftastic-js-structure-check/check.py --difft "$F1_DIFFT" --workspace "$AUTHORIZED_FIXTURES"
python3 -I -S -B scripts/probe_difftastic_js_structure_check.py "$F1_DIFFT"
```
