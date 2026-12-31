---
name: protobuf-wire-compatibility
description: Review one standalone Protocol Buffer schema before and after a change to identify wire-incompatible field changes.
license: MIT
---

1. Confirm the baseline and revision are authorized synthetic or redacted standalone .proto files. Identify the affected message and the field numbers consumers already use.
2. Verify the pinned Buf Linux x86_64 binary against the evidence. In a read-only, no-network sandbox, run python3 tools/buf-wire/check.py BUF_BINARY WORKSPACE BASE_PROTO REVISION_PROTO. The tool copies just the two inputs into an isolated scratch directory, selects the WIRE rules, and uses no registry.
3. Exit 0 passes the wire protocol rules. Exit 1 is a compatibility violation and exit 2 is an invalid input or unexecuted comparison. Report the field and the rule when a change fails.
4. Include a synthetic new field that passes and an incompatible type change at an existing field number that fails. Assess generated code and JSON mapping separately when consumers use them.
