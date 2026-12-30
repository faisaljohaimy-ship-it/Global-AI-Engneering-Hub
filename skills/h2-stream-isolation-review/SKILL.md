---
name: h2-stream-isolation-review
description: Verify a fixed two-stream in-memory HTTP/2 exchange and compare each stream's status and payload digest using hyper-h2.
---

For a scoped hyper-h2 stream isolation audit, run
`tools/http2-stream-contract/check.py` with the reviewed wheel set. Supply
the two expected verdicts for stream identifiers 1 and 3. Report completion
order, status and the digest bound to each stream.

The tool generates both request and response sequences internally. External
endpoints, caller-provided frames, application servers and live network
traffic are outside this fixture.
