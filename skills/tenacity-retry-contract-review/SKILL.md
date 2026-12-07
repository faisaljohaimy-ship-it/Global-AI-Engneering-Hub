---
name: tenacity-retry-contract-review
description: Verify Tenacity attempt counts and preset retry delays on a bounded in-memory fixture.
license: MIT
---

1. Select the reviewed official wheel and [local fixture](../../tools/tenacity-retry-contract/README.md).
2. Choose recovery, exhaustion, or a permanent error and provide the expected attempt count.
3. Report the attempts, scheduled delays, and terminal result. Include exit 1 when the observed contract differs.

Keep application imports, arbitrary callables, external requests, and real waits outside this fixture.
