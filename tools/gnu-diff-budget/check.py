"""Check the added and removed line budget for two bounded UTF-8 snapshots."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile


VERSION = "1:3.10-4"
MAX_BYTES = 64 * 1024
MAX_LINES = 2048
PINNED_RUNTIME = {
    "diff": (163_440, "ae8ef59bc4039e56ce184b6cd55e87526aceb72940e2c16a88113b2ae745613b"),
    "ld-linux-x86-64.so.2": (225_672, "8642358c60bdf4579911381070c69cc7b1a447809b73d483ce799c4421609d21"),
    "libc.so.6": (1_995_216, "cc7377e8816cefadbb4ee083f5387f67a4a883d90bc273160842a6ac075af662"),
}


def read_regular(path, limit, *, directory=None):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(descriptor, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("Expected a bounded regular file.")
        payload = source.read(limit + 1)
    if len(payload) > limit:
        raise ValueError("The input exceeded its size cap.")
    return payload


def snapshot(workspace, relative):
    if relative.is_absolute() or ".." in relative.parts or not relative.name:
        raise ValueError("Use a relative file within the approved workspace.")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(workspace, flags)
    try:
        for segment in relative.parts[:-1]:
            child = os.open(segment, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        payload = read_regular(relative.name, MAX_BYTES, directory=directory)
    finally:
        os.close(directory)
    line_count = payload.count(b"\n") + bool(payload and not payload.endswith(b"\n"))
    if b"\0" in payload or b"\r" in payload or line_count > MAX_LINES:
        raise ValueError("Expected at most 2048 UTF-8 lines with LF endings.")
    try:
        payload.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("Expected a UTF-8 text file.") from None
    return payload


def count_changes(runtime, before, after):
    with tempfile.TemporaryDirectory(prefix="f1-diff-budget-") as directory:
        folder = Path(directory)
        for name, (size, checksum) in PINNED_RUNTIME.items():
            payload = read_regular(runtime / name, size)
            if len(payload) != size or hashlib.sha256(payload).hexdigest() != checksum:
                raise ValueError("The native runtime does not match its reviewed digest.")
            member = folder / name
            member.write_bytes(payload)
            member.chmod(0o500)
        (folder / "before").write_bytes(before)
        (folder / "after").write_bytes(after)
        process = subprocess.run(
            ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session",
             "--clearenv", "--ro-bind", str(folder), "/inputs", "--chdir", "/",
             "--setenv", "LC_ALL", "C", "--", "/inputs/ld-linux-x86-64.so.2", "--library-path",
             "/inputs", "/inputs/diff", "--minimal", "--old-line-format=-",
             "--new-line-format=+", "--unchanged-line-format=", "--", "/inputs/before", "/inputs/after"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
            timeout=5, env={"PATH": "/usr/bin:/bin"},
        )
    added = process.stdout.count(b"+")
    removed = process.stdout.count(b"-")
    if process.returncode not in (0, 1) or added + removed != len(process.stdout):
        raise ValueError("Isolated GNU diff did not return valid line counts.")
    return added, removed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--max-changed", type=int, required=True)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        if not 0 <= args.max_changed <= 2 * MAX_LINES:
            raise ValueError("Expected a line budget between 0 and 4096.")
        workspace = args.workspace.resolve(strict=True)
        before, after = (snapshot(workspace, path) for path in (args.before, args.after))
        added, removed = count_changes(args.runtime, before, after)
    except (OSError, subprocess.TimeoutExpired):
        parser.error("Could not read the approved snapshots or run the isolated diff.")
    except ValueError as error:
        parser.error(str(error))
    within_budget = added + removed <= args.max_changed
    print(json.dumps({"added": added, "removed": removed, "within_budget": within_budget,
                      "maximum_changed": args.max_changed, "version": VERSION}, sort_keys=True))
    return 0 if within_budget else 1


if __name__ == "__main__":
    raise SystemExit(main())
