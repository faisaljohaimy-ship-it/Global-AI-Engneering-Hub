---
name: wasmtime-i32-add-review
description: Check wrapping i32 addition with the pinned Wasmtime engine and a generated no-import WebAssembly module.
license: MIT
---

1. Supply a synthetic JSON fixture with exactly three fields, each a signed i32 integer. Use `left` and `right` for the addends and `expected` for the signed result. The fixture must be a relative path under its authorized workspace.
2. Verify the reviewed Wasmtime executable and host runtime closure. Run the pinned Python using `-I -B tools/wasmtime-i32-add/check.py WORKSPACE FIXTURE_JSON WASMTIME_EXECUTABLE`. The checker generates the only module in a private directory, calls its fixed export with fuel, disables WASI, and runs without network access.
3. Report the actual and expected i32 results. Exit 0 confirms the expectation, exit 1 reports an arithmetic mismatch, and exit 2 reports invalid input or unavailable reviewed execution.
