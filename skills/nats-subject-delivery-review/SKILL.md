---
name: nats-subject-delivery-review
description: Verify whether synthetic NATS publications reach one exact or single-token wildcard subscription on offline loopback.
license: MIT
---

1. Prepare one small authorized JSON fixture with `subscription` and `cases`. The subscription starts with `fixture.` and may use one terminal `*` to match one subject token. Give each case a unique concrete `subject` and a boolean `delivered` expectation.
2. Use the pinned Linux x86-64 executable in `tools/nats-subject-delivery/README.md`. Run `python3 -I -S -B tools/nats-subject-delivery/check.py --workspace WORKSPACE --runtime RUNTIME fixture.json`.
3. Report the observed deliveries and the overall verdict. Exit 0 matches the expectations, exit 1 identifies a mismatch, and exit 2 means the fixture or reviewed runtime was refused or unavailable.
4. This checks only ephemeral core NATS subject delivery. Authorization, persistence, federation, client libraries and throughput require separate validation.
