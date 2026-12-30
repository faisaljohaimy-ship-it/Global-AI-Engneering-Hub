"""Qualify exact FTS5 citations, refresh, scope and CLI performance in private scratch."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
from statistics import median
import subprocess
import sys
import tempfile
import time

BASE = Path(__file__).resolve().parents[1]
TOOLS = BASE / "tools/offline-snapshot-research"
QUERIES = ("rollback signed review", "فهرسة الفهارس")


def run(tool, args, *, terms="", expected=0):
    started = time.perf_counter()
    process = subprocess.run([sys.executable, "-I", "-B", TOOLS / tool, *args],
                             input=terms.encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    elapsed = time.perf_counter() - started
    if process.returncode != expected:
        raise RuntimeError((process.returncode, process.stdout.decode(), process.stderr.decode()))
    return json.loads(process.stdout), elapsed


def args_for(root, paths):
    return ["--root", root, *(item for path in paths for item in ("--source", path))]


def lexical(root, paths, terms):
    return run("search.py", args_for(root, paths), terms=terms)


def indexed(command, index, root, paths, terms="", expected=0):
    return run("index_local.py", [command, "--index", index, *args_for(root, paths)], terms=terms, expected=expected)


def assert_same(lexical_output, output):
    for field in ("status", "matching_lines", "citations"):
        assert lexical_output[field] == output[field], (field, lexical_output, output)


def metrics(samples):
    sorted_values = sorted(samples)
    return {
        "samples": len(samples),
        "p50_ms": round(median(samples) * 1_000, 3),
        "p95_ms": round(sorted_values[math.ceil(0.95 * len(samples)) - 1] * 1_000, 3),
        "samples_ms": [round(value * 1_000, 3) for value in samples],
    }


def fixture(root):
    root.mkdir()
    paths = [f"source-{number:02d}.md" for number in range(16)]
    for file_number, path in enumerate(paths):
        lines = [f"Snapshot specimen {file_number} record {number} retains explicit visible markdown provenance "
                 "for the authorized repeat citation analysis batch. Fixed metadata only."
                 for number in range(300)]
        if file_number == 3:
            lines[70] = "Rollback procedure requires a signed review before production."
        if file_number == 10:
            lines[180] = "تتطلب فَهْرَسَة الفَهارِس قراءة بيانات البديل."
        (root / path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return paths


def synthetic_cases(scratch, trials):
    root = scratch / "snapshots"
    paths = fixture(root)
    index = scratch / "repeated.sqlite3"
    missing, _ = indexed("query", index, root, paths, QUERIES[0])
    assert missing["reason"] == "index-missing"
    built, build_seconds = indexed("build", index, root, paths)
    assert built["documents"] == len(paths) and built["indexed_lines"] == 16 * 300
    image = index.read_bytes()
    assert b"Rollback procedure" not in image and QUERIES[1].encode() not in image
    comparisons = {}
    for terms in QUERIES:
        timings = {"stateless": [], "indexed": []}
        for attempt in range(trials):
            if attempt % 2:
                actual, cached = indexed("query", index, root, paths, terms)
                expected, original = lexical(root, paths, terms)
            else:
                expected, original = lexical(root, paths, terms)
                actual, cached = indexed("query", index, root, paths, terms)
            timings["stateless"].append(original)
            timings["indexed"].append(cached)
            assert_same(expected, actual)
            assert actual["mode"] == "persistent-local-fts5"
            assert actual["citation_files_hashed"] == 1 and actual["matching_lines"] == 1
        comparisons[terms] = {"stateless": metrics(timings["stateless"]), "indexed": metrics(timings["indexed"]),
                              "example": actual}

    no_match, _ = indexed("query", index, root, paths, '"hummingbird" OR canyon*')
    assert no_match["mode"] == "persistent-local-fts5" and no_match["status"] == "no-results"
    assert no_match["citation_files_hashed"] == 0
    subset, _ = indexed("query", index, root, [paths[0]], QUERIES[0])
    assert subset["reason"] == "snapshot-scope-mismatch" and subset["status"] == "no-results"
    # Simulate a change in a source which was not a hit, with mtime restored.
    target = root / paths[0]
    before = target.stat()
    rows = target.read_text().splitlines()
    fresh = "Rollback requires a signed review before release."
    rows[5] = fresh.ljust(len(rows[5]))
    target.write_text("\n".join(rows) + "\n")
    os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = target.stat()
    assert (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns)
    assert before.st_ctime_ns != after.st_ctime_ns
    fallback, _ = indexed("query", index, root, paths, QUERIES[0])
    assert fallback["reason"] == "snapshot-stale" and fallback["matching_lines"] == 2
    assert fallback["citations"][0]["quote"].strip() == fresh
    rebuilt, _ = indexed("build", index, root, paths)
    refreshed, _ = indexed("query", index, root, paths, QUERIES[0])
    assert refreshed["mode"] == "persistent-local-fts5"
    assert_same(fallback, refreshed)

    saved = index.read_bytes()
    index.write_bytes(saved[:-1] + bytes([saved[-1] ^ 1]))
    corrupt, _ = indexed("query", index, root, paths, QUERIES[0])
    assert corrupt["reason"] == "index-corrupt"
    assert_same(refreshed, corrupt)
    index.write_bytes(saved)

    unrelated = scratch / "other.sqlite3"
    unrelated.write_bytes(b"preserve unrelated file")
    unrelated.chmod(0o600)
    refused, _ = indexed("build", unrelated, root, [paths[0]], expected=2)
    assert refused["status"] == "refused" and unrelated.read_bytes() == b"preserve unrelated file"

    symlink = root / "borrowed.md"
    symlink.symlink_to(target)
    refused, _ = indexed("build", index, root, [*paths, symlink.name], expected=2)
    assert refused["status"] == "refused" and index.read_bytes() == saved
    refused, _ = indexed("query", index, root, [".env"], QUERIES[0], expected=2)
    assert refused["status"] == "refused"

    return {
        "initial_build": built,
        "initial_build_ms": round(build_seconds * 1_000, 3),
        "queries": comparisons,
        "verified_live_fallback": missing["reason"],
        "untargeted_file_update_with_original_mtime_and_size": fallback["reason"],
        "rebuilt_matching_lines": refreshed["matching_lines"],
        "refreshed_index_bytes": rebuilt["index_bytes"],
        "scope_mismatch": subset["reason"],
        "index_corruption": corrupt["reason"],
        "unrelated_private_file_preserved": True,
        "no_match_files_hashed": no_match["citation_files_hashed"],
        "source_symlink_and_sensitive_path_refused": True,
    }


def repository_case(scratch, root):
    paths = ["AGENTS.md", "ARCHITECTURE.md", "tools/offline-snapshot-research/README.md"]
    index = scratch / "f1.sqlite3"
    built, _ = indexed("build", index, root, paths)
    expected, baseline = lexical(root, paths, "read only")
    actual, elapsed = indexed("query", index, root, paths, "read only")
    assert actual["mode"] == "persistent-local-fts5"
    assert_same(expected, actual)
    assert any(c["path"] == "ARCHITECTURE.md" and "gaie-verifier" in c["quote"] for c in actual["citations"])
    revision = subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD"], text=True).strip()
    for citation in actual["citations"]:
        committed = subprocess.check_output(["git", "-C", root, "show", f'{revision}:{citation["path"]}'])
        assert hashlib.sha256(committed).hexdigest() == citation["source_sha256"]
    return {
        "revision": revision, "paths": paths, "build": built, "query": actual,
        "indexed_ms": round(elapsed * 1_000, 3), "stateless_ms": round(baseline * 1_000, 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--trials", type=int, choices=range(3, 16), default=9)
    parser.add_argument("--outer-net")
    args = parser.parse_args()
    net_isolated = args.outer_net is not None and os.readlink("/proc/self/ns/net") != args.outer_net
    if args.outer_net is not None:
        assert net_isolated
    with tempfile.TemporaryDirectory(prefix="snapshot-index-", dir=args.scratch) as directory:
        scratch = Path(directory)
        proof = {
            "schema": "gaie.snapshot-index.probe/1",
            "net_namespace_differs_from_launcher": net_isolated,
            "sqlite_version": sqlite3.sqlite_version,
            "index_source_sha256": hashlib.sha256((TOOLS / "index_local.py").read_bytes()).hexdigest(),
            "lexical_source_sha256": hashlib.sha256((TOOLS / "search.py").read_bytes()).hexdigest(),
            "probe_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "synthetic": synthetic_cases(scratch, args.trials),
            "repository": repository_case(scratch, args.repository),
        }
    print(json.dumps(proof, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
