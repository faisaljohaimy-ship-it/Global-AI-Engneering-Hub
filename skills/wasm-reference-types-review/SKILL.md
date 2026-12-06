---
name: wasm-reference-types-review
description: Validate one authorized compiled WebAssembly module with reference types allowed or disabled, before handing it to its consumer.
---

1. Confirm the authorized .wasm file and whether the handoff permits reference types.
2. Use the [reviewed local validator](../../tools/wasm-feature-profile/README.md) and run check.py with the reviewed runtime, an authorized workspace, a relative module path, and the allow-reference-types or forbid-reference-types profile.
3. Report the exact profile and whether validation accepted, rejected or could not inspect the module. For rejections, report the byte offset and compiler diagnostic. Use a separate acceptance check for the eventual execution engine.
