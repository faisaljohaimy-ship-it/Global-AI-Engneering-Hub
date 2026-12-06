"""Exercise the fixed MemoryFileSystem visibility contract using bounded synthetic bytes."""

from importlib.metadata import entry_points
import json
import os
import sys


VERSION = "2026.9.0"
INPUT_LIMIT = 2048
OLD = "/f1-existing"
NEW = "/f1-created"
NEXT = "/f1-afterwards"
BASELINE = b"original fixture bytes"


class RequestedRollback(Exception):
    """Abort a synthetic transaction without hiding unexpected exceptions."""


def reject_constant(_):
    raise ValueError("expected finite integral fixture data")


def distinct_fields(fields):
    result = dict(fields)
    if len(result) != len(fields):
        raise ValueError("duplicate fixture field")
    return result


def read_fixture(raw):
    if not 0 < len(raw) <= INPUT_LIMIT:
        raise ValueError("bad fixture length")
    spec = json.loads(raw.decode("utf-8"), object_pairs_hook=distinct_fields,
                      parse_float=reject_constant, parse_constant=reject_constant)
    if (not isinstance(spec, dict) or set(spec) != {"outcome", "bytes", "expected"}
            or spec["outcome"] not in ("commit", "rollback") or not isinstance(spec["bytes"], list)
            or not 1 <= len(spec["bytes"]) <= 16
            or any(type(value) is not int or not 0 <= value <= 255 for value in spec["bytes"])):
        raise ValueError("bad fixture schema")
    expected = spec["expected"]
    if (not isinstance(expected, dict) or set(expected) != {"created", "replaced"}
            or any(type(value) is not bool for value in expected.values())):
        raise ValueError("bad expected visibility schema")
    return spec


def store(fs, path, payload):
    with fs.open(path, "wb") as resource:
        resource.write(payload)


def exercise(memory_class, spec):
    active = memory_class(global_store=False, skip_instance_cache=True)
    separate = memory_class(global_store=False, skip_instance_cache=True)
    payload = bytes(spec["bytes"])
    if active.store or separate.store or active.store is separate.store or memory_class.store:
        raise RuntimeError("memory instances did not start isolated")
    store(active, OLD, BASELINE)
    try:
        try:
            with active.transaction:
                store(active, OLD, b"replacement:" + payload)
                store(active, NEW, b"created:" + payload)
                if active.exists(NEW) or active.cat_file(OLD) != BASELINE or separate.store:
                    raise RuntimeError("staged files were visible before transaction completed")
                if spec["outcome"] == "rollback":
                    raise RequestedRollback
        except RequestedRollback:
            pass
        old_bytes = active.cat_file(OLD)
        if old_bytes not in (BASELINE, b"replacement:" + payload):
            raise RuntimeError("existing bytes outside the verified state domain")
        created = active.exists(NEW)
        if created and active.cat_file(NEW) != b"created:" + payload:
            raise RuntimeError("new bytes outside the verified state domain")
        after = {"created": created, "replaced": old_bytes != BASELINE}
        if separate.store or memory_class.store:
            raise RuntimeError("a file leaked into a separate or global store")
        store(active, NEXT, b"visible without another transaction")
        if not active.exists(NEXT) or active.cat_file(NEXT) != b"visible without another transaction":
            raise RuntimeError("transaction state prevented a later ordinary write")
    finally:
        for path in (OLD, NEW, NEXT):
            if active.exists(path):
                active.rm_file(path)
    if active.store or separate.store or memory_class.store:
        raise RuntimeError("memory stores did not clear after the fixture")
    return {"before_commit_hidden": True, "after": after, "independent_store": True,
            "next_write_visible": True, "cleared": True}


def main():
    if os.readlink("/proc/self/ns/net") == os.environ["F1_MEMORY_PARENT_NETNS"]:
        return 3
    try:
        spec = read_fixture(sys.stdin.buffer.read(INPUT_LIMIT + 1))
    except (ValueError, RecursionError):
        return 2
    sys.path.insert(0, "/tool/fsspec.whl")
    if entry_points(group="fsspec.specs"):
        return 3
    from fsspec import __version__
    from fsspec.implementations.memory import MemoryFileSystem

    if __version__ != VERSION:
        return 3
    try:
        verdict = exercise(MemoryFileSystem, spec)
    except (RuntimeError, OSError):
        return 3
    print(json.dumps({**verdict, "version": VERSION, "mode": spec["outcome"], "expected": spec["expected"]},
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
