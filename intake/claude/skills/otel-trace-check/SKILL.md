---
name: otel-trace-check
description: Check a Python handler's OpenTelemetry instrumentation offline - which spans it opens, their parent and child links, attributes, status and recorded exceptions - against a small JSON contract, using the SDK's in-memory exporter. Use for an explicit tracing or span instrumentation review. No collector, no network.
---

# OpenTelemetry trace check

Use this to prove a handler is instrumented the way its contract says, before any
collector or vendor is involved.

1. Write a contract next to the test fixtures, not in production code:
   ```json
   {"exact": true, "expect_exception": false,
    "spans": [{"name": "http.request", "parent": null},
              {"name": "db.query", "parent": "http.request",
               "attributes": {"db.system": "postgresql"}, "status": "UNSET"}]}
   ```
2. Install the pinned SDK into a private environment outside Git, with hashes:
   `python3 -m venv "$VENV" && "$VENV/bin/pip" install --require-hashes -r <skill-dir>/requirements.lock`.
   The lock holds four packages: opentelemetry-sdk 1.45.2, opentelemetry-api 1.45.2,
   opentelemetry-semantic-conventions 0.66b2 and typing-extensions 4.16.0. Do not
   add an OTLP or any other network exporter.
3. Run the checker on one callable that takes no arguments, such as a test driver
   that calls the handler with synthetic input:
   `"$VENV/bin/python" -I <skill-dir>/scripts/check_spans.py --module <file.py> --call <name> --contract <contract.json>`.
   It installs a tracer provider with only `SimpleSpanProcessor(InMemorySpanExporter())`,
   imports the module, calls it once, and prints JSON. It exits 0 when the contract
   holds, 1 when it does not, and 2 on a usage error.
4. Report the problems it lists: a missing span, a wrong parent, a missing or wrong
   attribute, a wrong status, a missing exception event, or an unexpected exception.

The checker imports and runs the named module, so use it only on code in the
authorized checkout. It proves instrumentation structure on synthetic input, not
production telemetry delivery.
