# Tenacity retry contract

The fixture runs Tenacity 9.2.1 on a fresh synthetic callable with a maximum of four attempts. The policy retries one synthetic transient exception. Tenacity calculates exponential delays capped at 750 milliseconds and the injected sleep callback records the values. Bubblewrap runs the worker in a fresh network namespace with read-only runtime mounts.

| Fixture | Attempts | Recorded delays | Outcome |
| --- | ---: | --- | --- |
| `recover` | 3 | 250 ms, 500 ms | Ready |
| `exhaust` | 4 | 250 ms, 500 ms, 750 ms | Budget exhausted |
| `permanent` | 1 | None | Permanent error propagated |

Use the [official PyPI wheel](https://pypi.org/project/tenacity/9.2.1/#files) `tenacity-9.2.1-py3-none-any.whl` with SHA-256 `9e56f17539296baab7beabb08b92f6ee3d7be92d8be72d763360677c2ad6580e`. The original source is [jd/tenacity at the reviewed revision](https://github.com/jd/tenacity/tree/4410996dd9a96864a2733ce0778bcaa112b72811) and carries the Apache-2.0 license.

```sh
/usr/bin/python3.13 -I -S -B tools/tenacity-retry-contract/check.py --wheels ./wheelhouse --scenario recover --expected-attempts 3
/usr/bin/python3.13 -I -S -B scripts/probe_tenacity_retry_contract.py --wheels ./wheelhouse
```

The checker returns 0 for a matching fixture, 1 for a contract mismatch, and 2 for a rejected input or unavailable isolation. It uses the reviewed Linux x86-64 CPython 3.13.5 runtime.
