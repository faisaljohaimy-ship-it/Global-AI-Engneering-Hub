# Jinja2 template input check

Check which context identifiers a restricted Jinja2 template refers to. Provide one synthetic UTF-8 JSON fixture directly under the approved root. The template can contain plain text, interpolation, name and attribute or bracket references, comparisons and boolean conditions, `if` branches, and simple `for` loops. A loop variable and `loop` are local to its body. The result includes variables from all branches, with `missing` names from the expected list and `unexpected` names from the syntax tree.

```json
{"template":"Hello {{ account.name }}{% if urgent %} {{ subject }}{% endif %}","expected_variables":["account","subject","urgent"]}
```

The review accepts a 4 KiB template within a 16 KiB fixture. Calls, filters, assignments, includes, inheritance, macros, floats and other syntax outside this profile are refused. The worker uses the real Jinja2 parser with no loader or extension and no context objects. The parser stage rejects Python compile and exec audit events and file, process and socket access. The adapter leaves the input unchanged and reports identifiers and line numbers without returning template content.

| Official wheel | SHA-256 | License |
| --- | --- | --- |
| `jinja2-3.1.6-py3-none-any.whl` | `85ece4451f492d0c13c5dd7c13a64681a86afae63a5f347908daf103ce6d2f67` | BSD-3-Clause |
| `markupsafe-3.0.4-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl` | `434139499bb20b502ed3baa1f169e618f924a97e7a777fea1a49446d80106cf6` | BSD-3-Clause |

Acquire the wheels from the Pallets project distributions [Jinja2 3.1.6](https://pypi.org/project/Jinja2/3.1.6/) and [MarkupSafe 3.0.4](https://pypi.org/project/MarkupSafe/3.0.4/). Their Python members and licenses match the official source distributions. The upstream tagged commits are [Jinja2 `15206881c006c79667fe5154fe80c01c65410679`](https://github.com/pallets/jinja/tree/15206881c006c79667fe5154fe80c01c65410679) and [MarkupSafe `ece26078ec168ebac69f02877238e68d4b376c91`](https://github.com/pallets/markupsafe/tree/ece26078ec168ebac69f02877238e68d4b376c91). The pinned wheel stays zipped, so the reviewed MarkupSafe Python fallback loads. No optional dependencies are installed.

The Linux amd64 worker runs read-only and without networking using Bubblewrap and util-linux `prlimit`. The wrapper verifies the Debian CPython 3.13 executable and five native libraries and mounts the standard library read-only.

```sh
python3 -I -S -B tools/jinja2-template-input-check/check.py --workspace "$AUTHORIZED_FIXTURES" --runtime "$WHEELS" fixture.json
python3 -I -S -B scripts/probe_jinja2_template_input_check.py "$WHEELS"
```

Exit 0 means the context inventory matches. Exit 1 reports a controlled mismatch. Exit 2 reports refusal or unavailable execution.
