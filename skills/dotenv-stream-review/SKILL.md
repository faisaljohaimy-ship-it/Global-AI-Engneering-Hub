---
name: dotenv-stream-review
description: Audit quoting, interpolation and bare-key behavior of the reviewed python-dotenv synthetic stream.
---

Use `tools/dotenv-stream-contract/check.py` for a scoped python-dotenv stream
review. The checker compares parsed values with fixed synthetic expectations.
Report interpolation, duplicate precedence, and the distinction between
a bare key and an explicitly empty assignment.

The parser receives an in-memory fixture in an empty isolated environment.
Real .env files, user environment bindings and credential sources are outside
the approved fixture.
