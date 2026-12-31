---
name: msgpack-message-framing-review
description: Verify byte-stream boundaries and typed scalar replay for a short synthetic MessagePack batch.
---

1. Confirm the request is for an offline MessagePack framing audit with approved synthetic values. Use the fixed record and fixture shape in `tools/msgpack-message-framing/README.md`.
2. Choose chunk size and the complete or truncated-tail variant. Use the exact official wheel and the reviewed CPython sandbox. Run the documented checker for the selected JSON fixture.
3. Report frame offsets, type preservation, complete frame count and any incomplete bytes or refusal. Run the documented probe for reproducible acceptance evidence.
