---
name: structlog-context-isolation-review
description: Verify in-memory structlog request context isolation and token reset across two synthetic asyncio tasks.
license: MIT
---

1. Use the [pinned structlog wheel and approved synthetic fixture](../../tools/structlog-context-isolation/README.md).
2. Run the offline check. It starts two overlapping tasks with fixed synthetic identities, binds request and nested context, resets their tokens, and checks that the enclosing task remains isolated.
3. Report the observed request mapping and lifecycle checks. A mismatched expectation is an exit 1 even if the underlying context remains correctly isolated.
4. Keep application logs, application logging configuration and credentials outside the fixture.
