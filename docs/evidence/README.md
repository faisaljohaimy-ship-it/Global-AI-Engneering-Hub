# Evidence files

Each file here records one run: what was run, where, and what came back. A dated file
describes the host and the revision it was made on, not the current state of every host.

## Current activation state

`gaie-20-layers/activation-v21.json` records the V21 synthetic engine smoke tests
on the measuring host. Each engine has a result checked through
`python3 hub.py invoke` under a scoped grant. The receipt includes three expected
denials and separate direct-entrypoint checks. The release engine uses
the synthetic Scenario G repository and performs zero network requests.
Optional tool probes were skipped in this run. Read the individual action
results for host restrictions and the extent of coverage.

`gaie-20-layers/local-tool-verification-v21.json` records separate live tests
of the approved Headroom SDK and Chromium via Playwright. It binds the
versions, source digests and scoped measurements for the developer host.

`scripts/activation_receipt.py` documents the regeneration commands.
`tests/test_activation_receipt.py` checks the current receipt, generator
and fixture digests, and validates the historical v1 schema.

## Dated history

These two files are kept exactly as they were measured. They are history, not current state:

| File | What it records | Why it is not current |
|---|---|---|
| `gaie-20-layers/activation.json` | The original v1 receipt for priority tools, Headroom, engines, and GAIE skills. | Each scope describes the recorded host and revision. |
| `capability-activation-2026-11-28.json` | The priority-tool run of an earlier session on 2026-11-28 (the receipt `activation/tools.json` points to). | It was made on another host. |
| `2026-11-28-operational-capability-validation.json` | The validation recorded for release tag `engineering-os-v0.1.3`. | Several versions it names (for example pydantic-ai, inspect-ai, Context7, Chrome DevTools MCP, ffmpeg, node, ripgrep) match neither the committed locks nor the current host. |

`hub.py capabilities` and `hub.py motions` print values recorded in the catalogue (such as
`installed`, `operational`, `runtime_verified`, `live_recheck_performed`). They are not host
detection and are not evidence that something runs on a given host.
