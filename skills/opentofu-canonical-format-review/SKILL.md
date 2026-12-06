---
name: opentofu-canonical-format-review
description: Check canonical OpenTofu formatting for one authorized synthetic HCL fixture using the pinned offline formatter.
license: MIT
---

1. Confirm a request for OpenTofu HCL formatting with one independently stored UTF-8 `.tf` fixture of at most 32 KiB under the authorized workspace.
2. Use the Linux x86-64 runtime pinned in `tools/opentofu-format-check/README.md`. Run `python3 -I -B tools/opentofu-format-check/check.py --runtime RUNTIME --workspace WORKSPACE --fixture RELATIVE.tf`. The adapter pipes the approved bytes to the formatter in a read-only, network-isolated sandbox.
3. Report the formatting classification and the fixture digest. Exit 0 means `formatted`. Exit 1 means `formatting-required` or `invalid-hcl`. Exit 2 means input or execution was unavailable.
4. Treat the result as HCL syntax and formatting evidence for this fixture. Provider schemas, infrastructure semantics, execution, and deployment are separate operations.
