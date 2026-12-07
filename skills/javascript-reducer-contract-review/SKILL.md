---
name: javascript-reducer-contract-review
description: Test a standalone synchronous JavaScript reducer against expected transitions and input immutability. Use for a focused local state reducer contract review.
---

1. Review the authorized standalone `.mjs` module before executing it. The default export must be a synchronous reducer accepting a state and an action. Choose synthetic JSON vectors with `state`, `action`, and `expected` fields. Give each object unique keys and use finite JavaScript-safe numbers.
2. Run `python3 tools/node-reducer-contract/check.py --binary NODE --workspace WORKSPACE --module REDUCER.mjs --cases CASES.json`. The fixed Node test driver expects the requested transition and preserves the original state and action values.
3. Report vector counts and outcome with the source revision and Node version. Exit 0 means every vector passed, exit 1 means a failed contract, and exit 2 means unusable input or setup.
4. Use `python3 scripts/probe_javascript_reducer_contract.py NODE` to reproduce the positive case, a wrong transition, and accidental state mutation. The runner uses no project package scripts or custom test configuration.
