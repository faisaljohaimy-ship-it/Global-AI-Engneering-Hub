#!/usr/bin/env python3
"""Add, inspect or roll back the GAIE instruction block in Codex AGENTS.md."""

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import gaie_codex_portable as portable

MANIFEST = Path(__file__).resolve().parents[1] / "plugins" / "gaie-universal" / ".codex-plugin" / "plugin.json"
FILE = "AGENTS.md"
MARKER = b"<!-- gaie-universal:"
HEADER = re.compile(
    rb"(?m)^<!-- gaie-universal:begin version=([0-9]+\.[0-9]+\.[0-9]+) "
    rb"previous=(absent|empty|nonempty) -->\n"
)
FOOTER = b"<!-- gaie-universal:end -->\n"
HUB_MARKERS = ("catalog/packs.json", "engineering_os/master_docs.py", "scripts/gaie_codex_bootstrap.py")
INSTRUCTIONS = b"""## GAIE engineering routing

For owner requests in English or Arabic to build, upgrade, speed up, audit, fix,
create motion for, or release a project, use the installed `gaie-universal:gaie-universal`
skill and route the exact request through the reviewed GAIE hub checkout. If
the skill is unavailable, use the reviewed checkout's
`python3 -B -m scripts.gaie_codex_route -- "<request>"` only after its Codex
projection check passes. Ask for clarification if the project is ambiguous.
Follow the selected repository's instructions, host permissions and approval
boundaries. A routing result does not grant authority to run or publish work.

"""


def release_version():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    version = manifest.get("version")
    if (manifest.get("name") != "gaie-universal"
            or not isinstance(version, str)
            or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)):
        raise ValueError("invalid GAIE plugin release manifest")
    return version


def instruction_block(version, previous):
    begin = f"<!-- gaie-universal:begin version={version} previous={previous} -->\n"
    return begin.encode("ascii") + INSTRUCTIONS + FOOTER


def find_block(raw):
    if raw is None or MARKER not in raw:
        return None
    begin = HEADER.search(raw)
    if begin is None or raw.count(MARKER) != 2:
        raise ValueError("ambiguous GAIE instructions; existing bytes preserved")
    version, previous = (part.decode("ascii") for part in begin.groups())
    wanted = instruction_block(version, previous)
    start = begin.start()
    end = start + len(wanted)
    if raw[start:end] != wanted:
        raise ValueError("edited GAIE instructions; existing bytes preserved")
    if previous == "nonempty":
        if start < 2 or raw[start - 2:start] != b"\n\n":
            raise ValueError("edited GAIE block separator; existing bytes preserved")
        start -= 2
    return version, previous, start, end


def target_directory(scope, target):
    if scope == "repo" and target is None:
        raise ValueError("--target is required for repo scope")
    path = Path(target or os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    if not path.is_absolute() or ".." in path.parts or path == Path(path.anchor):
        raise ValueError("target must be an absolute canonical directory")
    return path


@contextmanager
def target_lock(path, writable, create):
    directory = os.open(path.anchor, portable.DIR_FLAGS)
    try:
        for index, part in enumerate(path.parts[1:], 2):
            try:
                child = os.open(part, portable.DIR_FLAGS, dir_fd=directory)
            except FileNotFoundError:
                if not create or index != len(path.parts):
                    yield None
                    return
                portable._check_directory(directory)
                try:
                    os.mkdir(part, mode=0o700, dir_fd=directory)
                except FileExistsError:
                    pass
                child = os.open(part, portable.DIR_FLAGS, dir_fd=directory)
            os.close(directory)
            directory = child
        portable._check_directory(directory)
        fcntl.flock(directory, fcntl.LOCK_EX if writable else fcntl.LOCK_SH)
        portable._check_directory(directory)
        yield directory
    finally:
        os.close(directory)


def read_instructions(directory):
    return (None, None) if directory is None else portable._file_at(directory, FILE)


def replace_instructions(directory, raw, original, updated):
    def check_original():
        current, info = read_instructions(directory)
        if (current != raw or original is not None
                and (info is None or not os.path.samestat(info, original)
                     or info.st_mode != original.st_mode)):
            raise ValueError("AGENTS.md changed during the operation")

    if updated is None:
        check_original()
        os.unlink(FILE, dir_fd=directory)
        os.fsync(directory)
        return

    mode = 0o644 if original is None else stat.S_IMODE(original.st_mode)
    staged, identity = portable._stage_at(directory, updated, mode=mode)
    try:
        if original is not None:
            os.chmod(staged, mode, dir_fd=directory, follow_symlinks=False)
        portable._check_staged(directory, staged, identity, updated)
        check_original()
        if original is None:
            os.link(staged, FILE, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        else:
            os.replace(staged, FILE, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        portable._remove_staged(directory, staged, identity)


def operate(command, scope, path, version, applied):
    with target_lock(path, applied, create=scope == "global" and command == "install" and applied) as directory:
        if scope == "repo":
            git = None if directory is None else git_marker(directory)
            if git is None or not (stat.S_ISREG(git.st_mode) or stat.S_ISDIR(git.st_mode)):
                raise ValueError("repo scope requires the root of an existing Git checkout")
        if command != "status" and all(portable._read_at(directory, marker) is not None for marker in HUB_MARKERS):
            raise ValueError("the Hub's tracked AGENTS.md is protected")
        if directory is None and applied and command == "install":
            raise ValueError("the Codex home parent directory must already exist")
        raw, original = read_instructions(directory)
        managed = find_block(raw)
        installed = managed[0] if managed else None
        if command == "status":
            return "installed" if managed else "absent", installed
        if installed is not None and installed != version:
            raise ValueError(f"installed version {installed} differs from requested version {version}")
        if command == "install":
            if managed:
                return "unchanged", installed
            previous = "absent" if raw is None else "nonempty" if raw else "empty"
            prefix = raw + b"\n\n" if raw else b""
            updated = prefix + instruction_block(version, previous)
            if len(updated) > portable.LIMIT:
                raise ValueError("added instructions would exceed the installer safety limit")
            if applied:
                replace_instructions(directory, raw, original, updated)
            return ("installed", version) if applied else ("would install", None)
        if not managed:
            return "already absent", None
        _, previous, start, end = managed
        updated = raw[:start] + raw[end:]
        if applied:
            replace_instructions(directory, raw, original,
                                 None if not updated and previous == "absent" else updated)
        return ("rolled back", None) if applied else ("would roll back", installed)


def git_marker(directory):
    try:
        return os.stat(".git", dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("install", "status", "rollback"))
    parser.add_argument("--scope", required=True, choices=("global", "repo"))
    parser.add_argument("--target", help="absolute repo root or explicit Codex home")
    parser.add_argument("--version", help="exact plugin release version for install or rollback")
    parser.add_argument("--apply", action="store_true", help="apply the planned instruction change")
    args = parser.parse_args(argv)
    try:
        version = release_version()
        if args.command == "status":
            if args.version or args.apply:
                raise ValueError("status is read-only")
        elif args.version != version:
            raise ValueError(f"use the reviewed package checkout for exact version {args.version or '(missing)'}")
        path = target_directory(args.scope, args.target)
        status, installed = operate(args.command, args.scope, path, version, args.apply)
        print(json.dumps({"status": status, "file": str(path / FILE), "installed_version": installed,
                          "package_version": version, "applied": args.apply}))
        return 0
    except (OSError, ValueError, TypeError) as error:
        print(json.dumps({"status": "error", "error": str(error)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
