"""Read-only dashboard over the hub's existing evidence."""

import datetime
import json
import subprocess
import sys
import time
from collections import Counter

from sdk.engineering_sdk import checkout_guard

from . import capability_index, control, layers, release_engine


def resource_counts(entries):
    tests = Counter(entry["test"]["status"] for entry in entries)
    bindings = Counter(entry["observation_binding"] for entry in entries)
    return {
        "discovered": len(entries),
        "registered": sum(entry["registered"] for entry in entries),
        "approved": sum(entry["approved"] for entry in entries),
        "installed": sum(entry["installed"] is True for entry in entries),
        "installation_unknown": sum(entry["installed"] is None for entry in entries),
        "tested": sum(entry["tested"] for entry in entries),
        "passed": tests["passed"],
        "failed": tests["failed"],
        "blocked": tests["blocked"],
        "source_mismatch": bindings["source-mismatch"],
        "foreign_environment": bindings["foreign-environment"],
        "active": None,
    }


def snapshot(*, layer_state=None, evidence_path=None):
    started = time.perf_counter()
    version = release_engine.hub_version_status()
    version_label = version["version"]
    if not isinstance(version_label, str) or not release_engine.SEMVER.fullmatch(version_label):
        version_label = None
    head = release_engine._git(control.ROOT, "rev-parse", "HEAD").strip()
    try:
        checkout_guard(control.ROOT)
        dirty = bool(release_engine._git(control.ROOT, *release_engine.CLEAN_STATUS))
    except (OSError, ValueError, subprocess.CalledProcessError):
        dirty = None
    layer_rows = layers.status(state_dir=layer_state)
    index = capability_index.build(evidence_path=evidence_path)
    environment = index["environment"]
    layer_counts = Counter(row["status"] for row in layer_rows)
    return {
        "schema_version": 1,
        "status": "observed",
        "captured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "checkout": {"head": head, "dirty": dirty, "version": version_label, "version_consistent": version["consistent"]},
        "layers": {
            "evidence_scope": "source-bound-receipts",
            "total": len(layer_rows),
            "verified": layer_counts["VERIFIED"],
            "failed": layer_counts["FAILED"],
            "incomplete": layer_counts["INCOMPLETE"],
            "unverified": layer_counts["UNVERIFIED"],
            "source_mismatch": sum(bool(row["changed"]) for row in layer_rows),
            "entries": [{"id": row["id"], "status": row["status"]} for row in layer_rows],
        },
        "resources": {
            "evidence_scope": ("missing" if environment is None else
                               "current-environment" if environment["matches_current"] else "foreign-environment"),
            "index_sha256": index["source_sha256"],
            "skills": resource_counts([row for row in index["entries"] if row["kind"] == "local-skill"]),
            "tools": resource_counts([row for row in index["entries"] if row["kind"] == "external-tool"]),
        },
        "activity": {"agents": None, "mcp": None, "model_cost": None, "production_release": None},
        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
    }


def table(report):
    checkout, layer_rows, resources = report["checkout"], report["layers"], report["resources"]
    state = {True: "modified", False: "clean", None: "unverified"}[checkout["dirty"]]
    lines = [
        f"F1 | OS {checkout['version'] or 'unknown'} | {checkout['head'][:12]} | {state} | {report['duration_ms']} ms",
        f"{report['captured_at']}   Source-bound layer receipts {layer_rows['verified']}/{layer_rows['total']} verified",
    ]
    entries = layer_rows["entries"]
    for start in range(0, len(entries), 4):
        lines.append("   ".join(f"{row['id']} {row['status']:<10}" for row in entries[start:start + 4]))
    lines.extend(["", "Resource  Discovered  Registered  Installed  Tested  Passed  Active"])
    for kind in ("skills", "tools"):
        row = resources[kind]
        lines.append(f"{kind:<9} {row['discovered']:>10}  {row['registered']:>10}  "
                     f"{row['installed']:>9}  {row['tested']:>6}  {row['passed']:>6}  unknown")
    lines.extend([
        "",
        f"Capability evidence  {resources['evidence_scope']}",
        f"Unknown installations  {resources['skills']['installation_unknown']} skills, "
        f"{resources['tools']['installation_unknown']} tools",
        "Activity unverified  agents, MCP, model cost, production release",
    ])
    return "\n".join(lines)


def run(*, layer_state=None, evidence_path=None, interval=None, as_json=False):
    try:
        while True:
            try:
                report = snapshot(layer_state=layer_state, evidence_path=evidence_path)
                output = json.dumps(report, ensure_ascii=False) if as_json else table(report)
                code = 0
            except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, subprocess.CalledProcessError):
                reason = "Cannot read or validate dashboard inputs."
                output = json.dumps({"status": "error", "reason": reason}) if as_json else reason
                code = 2
            if interval is not None and sys.stdout.isatty() and not as_json:
                print("\033[H\033[2J", end="")
            print(output, flush=True)
            if interval is None:
                return code
            time.sleep(interval)
    except KeyboardInterrupt:
        return 0
