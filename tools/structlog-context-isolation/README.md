# Offline structlog request context isolation

Verify that two overlapping asyncio tasks keep their own request context. The fixed logger runs structlog's contextvars merge and JSON renderer through an in-memory return logger. A two-phase barrier holds both requests in overlapping scopes. The checker verifies distinct request values, nested scope isolation and token reset, and the parent context before, during and after the tasks. Synthetic records remain in memory.

Select one synthetic JSON fixture from an authorized directory. It contains only the two expected synthetic names.

```json
{"expected_requests":{"alpha":"synthetic-alpha","beta":"synthetic-beta"}}
```

The observed request IDs are fixed. Swap the expected values or expect the same value for both tasks to verify a controlled exit 1 while the actual requests remain separate. Extra settings, processors and log paths are refused. The isolated worker uses no application configuration or log targets.

Obtain the official [structlog 26.1.0 wheel](https://pypi.org/project/structlog/26.1.0/), licensed under MIT or Apache-2.0. Its SHA-256 is `e081a26d6c373e6d201eca24eede26d8ffab07f88f477822e679183428d3d91e`. The wrapper verifies the wheel, Debian CPython 3.13 and linked library pins, then runs the worker in a fresh Bubblewrap namespace without access to the host network. Structlog has no mandatory third-party dependencies on this Python version.

```sh
python3 -I -S -B tools/structlog-context-isolation/check.py \
  --workspace WORKSPACE --wheels WHEELS requests.json
python3 -I -S -B scripts/probe_structlog_context_isolation.py --wheels WHEELS
```

Exit 0 confirms the context and expectations. Exit 1 reports a mismatch. Exit 2 identifies refused inputs or unavailable execution.
