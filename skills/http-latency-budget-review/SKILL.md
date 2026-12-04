---
name: http-latency-budget-review
description: Check the p95 budget of an authorized synthetic HTTP endpoint with Grafana k6. Use for explicit HTTP latency reviews against a throwaway loopback fixture.
---

1. Confirm the agreed p95 limit in milliseconds. Use a disposable endpoint with synthetic data and a Linux network sandbox that has only loopback. Keep credentials, proxies and external services out of the run.
2. Verify the local k6 binary's version and checksum from the linked [upstream v2.4.0 release](https://github.com/grafana/k6/releases/tag/v2.4.0) and the F1 evidence. If the reviewed executable is unavailable, report the missing runtime.
3. From inside the sandbox, set `F1_LATENCY_URL` to the literal `http://127.0.0.1:<port>/<path>`, set `F1_LATENCY_BUDGET_MS` to the agreed whole-number limit, and run `<reviewed-k6> run --quiet --no-usage-report skills/http-latency-budget-review/latency.js`.
4. Report the p95 duration, limit, sample count, correct responses and k6 exit status. Success requires all five responses to be HTTP 200 and p95 to be strictly below the limit. A threshold failure returns 99. Five requests establish the local guard behavior. A representative workload needs separately scoped evidence.
