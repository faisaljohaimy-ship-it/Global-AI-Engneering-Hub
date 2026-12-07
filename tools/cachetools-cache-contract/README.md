# Offline cachetools eviction and expiry

The real cachetools `LRUCache` fills two slots, refreshes one key by reading it, then forces eviction. It also checks recency after an update. A separate `TTLCache` receives a fixed synthetic clock. It verifies that rewriting a value refreshes its expiry, reading a value leaves its deadline intact, and expired values disappear at their exact deadlines.

The caller supplies two expected labels. All cache keys, values, capacity, clock steps and event order come from the worker. The checker has no caller data-file input and keeps cache state in memory for one invocation.

Obtain the official [cachetools 8.0.5 MIT wheel](https://pypi.org/project/cachetools/8.0.5/). Its filename is `cachetools-8.0.5-py3-none-any.whl` and SHA-256 is `bfde872a3964b249d4d8ff61a426010e44b2fa95c1984685831f84ceb678dca6`. The checker verifies the wheel, Debian CPython 3.13 and linked library pins before launching a fresh Bubblewrap worker without host networking.

```sh
python3 -I -S -B tools/cachetools-cache-contract/check.py --wheels WHEELS \
  --lru-victim beta --ttl-first-expired beta
python3 -I -S -B scripts/probe_cachetools_cache_contract.py --wheels WHEELS
```

Exit 0 confirms both contracts and expected labels. Exit 1 reports a disagreement with the observed result. Exit 2 identifies a refusal or unavailable runtime. Substitute `alpha` for either expectation to exercise its controlled mismatch.
