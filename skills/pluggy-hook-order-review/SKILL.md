---
name: pluggy-hook-order-review
description: Verify pluggy hook priorities and unregister behavior for a fixed local registry fixture.
---

Use `tools/pluggy-hook-order/check.py` for a scoped pluggy hook priority or
registration order audit. Choose only the documented fixture labels. Compare
the actual output before and after a named fixture hook is removed.

The worker invokes three fixed in-memory implementations in a fresh registry.
Installed or third-party plugins and lifecycle behavior of native client
hooks are outside the tested contract.
