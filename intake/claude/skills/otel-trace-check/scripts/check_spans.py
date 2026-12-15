"""Check a Python callable's OpenTelemetry spans offline against a JSON contract.

    python3 -I check_spans.py --module handler.py --call drive --contract contract.json

The callable runs once under a tracer provider whose only processor is
SimpleSpanProcessor(InMemorySpanExporter()). No other exporter is configured, so
nothing leaves the process. Output is JSON on stdout. Exit 0: the contract holds.
Exit 1: it does not. Exit 2: usage error.

Contract keys:
  spans             list of {"name", optional "parent" (a span name or null for a
                    root), "attributes" (exact values), "status" (UNSET, OK or
                    ERROR), "exception_event" (true when an exception must be recorded)}
  exact             true when no other span may exist
  expect_exception  true when the callable must raise
"""

import argparse
import importlib.util
import json
import pathlib
import sys

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter


MAX_CONTRACT_BYTES = 64 * 1024
STATUSES = {"UNSET", "OK", "ERROR"}


def _plain(value):
    return list(value) if isinstance(value, tuple) else value


def load_contract(path):
    data = pathlib.Path(path).read_bytes()
    if len(data) > MAX_CONTRACT_BYTES:
        raise ValueError("contract too large")
    contract = json.loads(data)
    spans = contract.get("spans") if isinstance(contract, dict) else None
    if not isinstance(spans, list) or not spans:
        raise ValueError("contract needs a non-empty spans list")
    for want in spans:
        if not isinstance(want, dict) or not isinstance(want.get("name"), str) or not want["name"]:
            raise ValueError("every expected span needs a name")
        if "status" in want and want["status"] not in STATUSES:
            raise ValueError(f"unknown status {want['status']!r}")
        if not isinstance(want.get("attributes", {}), dict):
            raise ValueError("attributes must be an object")
    return contract


def record(module_path, call):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    spec = importlib.util.spec_from_file_location("otel_trace_check_target", module_path)
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load {module_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    target = getattr(module, call, None)
    if not callable(target):
        raise ValueError(f"{call} is not a callable in {module_path}")
    raised = None
    try:
        target()
    except Exception as exc:  # the contract decides whether this is expected
        raised = type(exc).__name__
    provider.force_flush()
    spans = []
    for span in exporter.get_finished_spans():
        spans.append({
            "name": span.name,
            "id": format(span.context.span_id, "016x"),
            "parent_id": format(span.parent.span_id, "016x") if span.parent else None,
            "status": span.status.status_code.name,
            "attributes": {key: _plain(value) for key, value in (span.attributes or {}).items()},
            "events": [event.name for event in span.events],
        })
    provider.shutdown()
    return spans, raised


def check(spans, raised, contract):
    names = {span["id"]: span["name"] for span in spans}
    problems = []
    if bool(raised) != bool(contract.get("expect_exception", False)):
        problems.append(f"callable raised {raised}" if raised else "callable did not raise as expected")
    for want in contract["spans"]:
        found = [span for span in spans if span["name"] == want["name"]]
        if not found:
            problems.append(f"missing span {want['name']}")
            continue
        span = found[0]
        if "parent" in want:
            actual = names.get(span["parent_id"]) if span["parent_id"] else None
            if actual != want["parent"]:
                problems.append(f"span {want['name']} has parent {actual}, expected {want['parent']}")
        for key, value in want.get("attributes", {}).items():
            if span["attributes"].get(key) != value:
                problems.append(f"span {want['name']} attribute {key} is {span['attributes'].get(key)!r}, expected {value!r}")
        if "status" in want and span["status"] != want["status"]:
            problems.append(f"span {want['name']} status is {span['status']}, expected {want['status']}")
        if want.get("exception_event") and "exception" not in span["events"]:
            problems.append(f"span {want['name']} recorded no exception event")
    if contract.get("exact"):
        expected = sorted(want["name"] for want in contract["spans"])
        actual = sorted(span["name"] for span in spans)
        if actual != expected:
            problems.append(f"spans {actual} differ from the exact contract {expected}")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check OpenTelemetry spans offline against a contract.")
    parser.add_argument("--module", required=True)
    parser.add_argument("--call", required=True)
    parser.add_argument("--contract", required=True)
    args = parser.parse_args(argv)
    try:
        contract = load_contract(args.contract)
        spans, raised = record(args.module, args.call)
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}))
        return 2
    problems = check(spans, raised, contract)
    print(json.dumps({"status": "fail" if problems else "pass", "raised": raised, "problems": problems,
                      "spans": [{key: span[key] for key in ("name", "status", "attributes", "events")} | {
                          "parent": names_parent(spans, span)} for span in spans]}, indent=2, sort_keys=True))
    return 1 if problems else 0


def names_parent(spans, span):
    names = {row["id"]: row["name"] for row in spans}
    return names.get(span["parent_id"]) if span["parent_id"] else None


if __name__ == "__main__":
    sys.exit(main())
