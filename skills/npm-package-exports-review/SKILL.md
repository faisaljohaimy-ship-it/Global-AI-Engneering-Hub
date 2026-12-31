---
name: npm-package-exports-review
description: Review whether a JavaScript package's export map resolves to files included by npm pack. Use for an explicit npm package exports audit in an authorized checkout.
---

1. Locate the candidate package directory and its `package.json`. Use an approved build output that contains just the intended public files.
2. Use the reviewed local `publint@0.3.25` runtime and npm. In the read-only, no-network sandbox with a private home, run `node <pinned-publint>/src/cli.js --strict --pack npm <authorized-package-dir>`. Set `npm_config_offline=true`, `npm_config_ignore_scripts=true`, and `npm_config_userconfig=/dev/null`.
3. Report the export condition and path for each finding. In particular, distinguish absent targets from targets that exist locally but are excluded from the computed npm pack list.
4. Keep the run local and read-only. The npm pack dry run reports metadata. Package publishing, installation by consumers, and runtime compatibility require their own evidence.
