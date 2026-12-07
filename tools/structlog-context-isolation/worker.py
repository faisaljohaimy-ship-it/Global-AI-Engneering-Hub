"""Observe fixed in-memory structlog events from overlapping synthetic requests."""

import asyncio
from importlib.metadata import version
import json
import socket
import sys


REQUESTS = {"alpha": "synthetic-alpha", "beta": "synthetic-beta"}
PARENT = {"service": "fixture", "scope": "parent"}


def distinct_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON object key")
    return result


def load_fixture():
    fixture = json.loads(sys.stdin.buffer.read(513), object_pairs_hook=distinct_keys)
    if (not isinstance(fixture, dict) or set(fixture) != {"expected_requests"}
            or not isinstance(fixture["expected_requests"], dict)
            or set(fixture["expected_requests"]) != set(REQUESTS)
            or any(value not in tuple(REQUESTS.values()) for value in fixture["expected_requests"].values())):
        raise ValueError("Expected exactly two named synthetic request expectations")
    return fixture["expected_requests"]


def captured_context(logger, event):
    record = json.loads(logger.info(event))
    if record.pop("event") != event:
        raise RuntimeError("Unexpected fixed event")
    return record


async def measure_request(logger, context, name, request, entered, nested, release):
    initial = captured_context(logger, "request-start")
    request_token = context.bind_contextvars(scope="request", request_id=request)
    try:
        await entered.wait()
        active = captured_context(logger, "requests-overlap")
        nested_token = context.bind_contextvars(scope="nested", operation=name)
        try:
            await nested.wait()
            await release.wait()
            inner = captured_context(logger, "nested-scope")
        finally:
            context.reset_contextvars(**nested_token)
        restored = captured_context(logger, "nested-reset")
    finally:
        context.reset_contextvars(**request_token)
    after = captured_context(logger, "request-reset")
    return {"initial": initial, "active": active, "nested": inner, "restored": restored, "after": after}


async def evaluate(logger, context, expected):
    context.clear_contextvars()
    context.bind_contextvars(**PARENT)
    entered = asyncio.Barrier(3)
    nested = asyncio.Barrier(3)
    release = asyncio.Event()
    try:
        async with asyncio.TaskGroup() as group:
            tasks = {
                name: group.create_task(measure_request(logger, context, name, request, entered, nested, release))
                for name, request in REQUESTS.items()
            }
            await entered.wait()
            parent_during_requests = captured_context(logger, "parent-requests-overlap")
            await nested.wait()
            parent_during_nested = captured_context(logger, "parent-nested-overlap")
            release.set()
        parent_after = captured_context(logger, "parent-after-requests")
    finally:
        context.clear_contextvars()
    parent_cleared = captured_context(logger, "parent-cleared") == {}
    reports = {name: task.result() for name, task in tasks.items()}
    actual_requests = {name: row["active"].get("request_id") for name, row in reports.items()}
    checks = {
        "distinct_overlapping_requests": actual_requests == REQUESTS,
        "no_request_context_before_or_after": all(row["initial"] == row["after"] == PARENT for row in reports.values()),
        "parent_context_unchanged": parent_during_requests == parent_during_nested == parent_after == PARENT,
        "parent_context_cleared": parent_cleared,
        "nested_scope_isolated": all(
            row["nested"] == {**PARENT, "scope": "nested", "request_id": REQUESTS[name], "operation": name}
            for name, row in reports.items()
        ),
        "nested_tokens_restored": all(
            row["restored"] == row["active"] == {**PARENT, "scope": "request", "request_id": REQUESTS[name]}
            for name, row in reports.items()
        ),
    }
    matched = all(checks.values()) and actual_requests == expected
    return int(not matched), {
        "status": "matched" if matched else "isolation-mismatch", "version": "26.1.0",
        "requests": actual_requests, "checks": checks, "network_interfaces": ["lo"],
    }


def main():
    try:
        expected = load_fixture()
    except (ValueError, RecursionError):
        return 2, {"status": "refused", "reason": "Expected exactly two named synthetic request expectations"}
    sys.path.insert(0, sys.argv[1])
    import structlog

    if version("structlog") != "26.1.0" or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("Unexpected structlog version or offline network namespace")
    logger = structlog.wrap_logger(
        structlog.ReturnLogger(),
        processors=(structlog.contextvars.merge_contextvars, structlog.processors.JSONRenderer(sort_keys=True)),
        wrapper_class=structlog.BoundLogger, context_class=dict, cache_logger_on_first_use=True,
    )
    return asyncio.run(evaluate(logger, structlog.contextvars, expected))


if __name__ == "__main__":
    status, report = main()
    print(json.dumps(report, sort_keys=True))
    raise SystemExit(status)
