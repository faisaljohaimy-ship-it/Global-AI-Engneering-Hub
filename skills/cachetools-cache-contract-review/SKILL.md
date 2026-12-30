---
name: cachetools-cache-contract-review
description: Verify fixed synthetic LRU eviction and time-to-live expiry in cachetools without application code or files.
license: MIT
---

1. Select the [reviewed official wheel and fixed checker](../../tools/cachetools-cache-contract/README.md).
2. Run the two in-memory scenarios with the expected first LRU eviction and first TTL expiration. The TTL clock advances through fixed ticks inside the worker.
3. Report the observed victims, exact expiration boundaries, and process verdict. An incorrect expected victim returns exit 1 and still reports the actual outcome.
4. Keep application caches, persistence, timing measurements, and arbitrary cache keys outside this fixture.
