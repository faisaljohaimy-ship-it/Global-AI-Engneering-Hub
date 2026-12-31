"""Measure the real local selector with 1,000 synthetic skills and 1,000 tools."""

import json
import statistics
import time

from engineering_os.on_demand import Index


def sample(operation, count):
    durations = []
    for _ in range(count):
        start = time.perf_counter_ns()
        operation()
        durations.append((time.perf_counter_ns() - start) / 1_000_000)
    ordered = sorted(durations)
    return {"median_ms": round(statistics.median(ordered), 6),
            "p95_ms": round(ordered[(95 * len(ordered) + 99) // 100 - 1], 6), "samples": count}


def main():
    rows = [
        {"id": f"{kind}-{number}", "kind": kind, "intents": ["audit"],
         "triggers": [[f"en{kind}{number}", f"عربي{kind}{number}"], ["review"]]}
        for kind in ("skill", "tool") for number in range(1000)
    ]
    index = Index(rows)
    cases = [
        ("ordinary", ["weather", "today"], None),
        ("arabic", ["عربيskill55", "review"], "skill-55"),
        ("english", ["entool125", "review"], "tool-125"),
    ]
    checks = []
    for language, terms, expected in cases:
        chosen = index.select(terms, "audit")
        if (chosen["id"] if chosen else None) != expected:
            raise RuntimeError(f"invalid selection for {language}")
        wire_hint = json.dumps({"id": chosen["id"], "kind": chosen["kind"]}, ensure_ascii=False) if chosen else ""
        checks.append({"case": language, "selected": expected, "hint_bytes": len(wire_hint.encode()),
                       "lookup": sample(lambda: index.select(terms, "audit"), 1000)})
    report = {
        "scope": "Prebuilt in-memory selector; no skill bodies, hooks, tools or model calls.",
        "synthetic_items": {"skill": 1000, "tool": 1000},
        "index_build": sample(lambda: Index(rows), 30),
        "checks": checks, "model_calls": 0, "tool_calls": 0,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
