"""Verify a local v2 Git bundle's prerequisites against an authorized small Git directory."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


VERSION = "2.47.3"
RUNTIME = {
    "git": (4_082_768, "356db14e102d68a1a37d8a1ac577dfd678d45d46e92f468bef8b7154e7bfdc60"),
    "ld-linux-x86-64.so.2": (225_672, "8642358c60bdf4579911381070c69cc7b1a447809b73d483ce799c4421609d21"),
    "libc.so.6": (1_995_216, "cc7377e8816cefadbb4ee083f5387f67a4a883d90bc273160842a6ac075af662"),
    "libpcre2-8.so.0": (711_216, "92e9b4167f9bbc237ca8f5526d82ee99ec9f8dbd0270ef1dd0ab24e2217f48e3"),
    "libz.so.1": (125_376, "6c13931760210e8b391b63a337dfe4071346c4ad6e3827694edb7b6989bb16dd"),
}
LIMIT = 64 * 1024 * 1024
HISTORY_LIMIT = 4096
OID_DIRECTORY = re.compile(r"[0-9a-f]{2}")
LOOSE_OBJECT = re.compile(r"[0-9a-f]{38}")
PACK_OBJECT = re.compile(r"pack-[0-9a-f]{40}\.(?:idx|pack)")
REF = re.compile(rb"(?:[0-9a-f]{40}|ref: refs/[A-Za-z0-9_./-]+)\n?")


def bounded(path, maximum):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= maximum:
            raise ValueError("expected a bounded regular file")
        binary = handle.read(maximum + 1)
    if len(binary) > maximum:
        raise ValueError("file exceeded the input byte limit")
    return binary


def stage_runtime(source, destination):
    destination.mkdir()
    for name, (size, expected_hash) in RUNTIME.items():
        data = bounded(source / name, size)
        if len(data) != size or sha256(data).hexdigest() != expected_hash:
            raise ValueError(f"runtime component does not match the reviewed Debian artifact: {name}")
        output = destination / name
        output.write_bytes(data)
        output.chmod(0o500 if name in {"git", "ld-linux-x86-64.so.2"} else 0o400)


def sandbox_runtime(runtime):
    return [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
        "--setenv", "HOME", "/tmp", "--setenv", "LC_ALL", "C", "--setenv", "PATH", "/tool",
        "--setenv", "GIT_EXEC_PATH", "/tool", "--setenv", "GIT_CONFIG_NOSYSTEM", "1",
        "--setenv", "GIT_CONFIG_GLOBAL", "/dev/null", "--setenv", "GIT_OPTIONAL_LOCKS", "0",
        "--setenv", "GIT_NO_REPLACE_OBJECTS", "1", "--setenv", "GIT_TERMINAL_PROMPT", "0",
        "--ro-bind", str(runtime / "git"), "/tool/git",
        "--ro-bind", str(runtime / "ld-linux-x86-64.so.2"), "/lib64/ld-linux-x86-64.so.2",
        "--ro-bind", str(runtime / "libc.so.6"), "/lib/x86_64-linux-gnu/libc.so.6",
        "--ro-bind", str(runtime / "libpcre2-8.so.0"), "/lib/x86_64-linux-gnu/libpcre2-8.so.0",
        "--ro-bind", str(runtime / "libz.so.1"), "/lib/x86_64-linux-gnu/libz.so.1",
    ]


def stage_objects(receiver, destination):
    store = receiver / "objects"
    if store.is_symlink() or not store.is_dir():
        raise ValueError("receiver requires a local objects directory")
    info = store / "info"
    if info.is_symlink() or any((info / name).exists() or (info / name).is_symlink()
                                 for name in ("alternates", "http-alternates")):
        raise ValueError("external object alternates are outside this check")
    remaining = LIMIT
    count = 0
    for folder in store.iterdir():
        if folder.name == "info":
            continue
        pattern = PACK_OBJECT if folder.name == "pack" else LOOSE_OBJECT
        if (folder.is_symlink() or not folder.is_dir()
                or (folder.name != "pack" and not OID_DIRECTORY.fullmatch(folder.name))):
            raise ValueError("unsupported object storage layout")
        target = destination / folder.name
        target.mkdir()
        for source in folder.iterdir():
            if folder.name == "pack" and source.suffix in {".bitmap", ".keep", ".rev", ".mtimes"}:
                continue
            if not pattern.fullmatch(source.name) or count >= 1024:
                raise ValueError("unsupported object filename or object count")
            content = bounded(source, remaining)
            (target / source.name).write_bytes(content)
            remaining -= len(content)
            count += 1


def stage_refs(receiver, destination):
    refs = receiver / "refs"
    if refs.is_symlink() or not refs.is_dir():
        raise ValueError("receiver requires a local refs directory")
    head = bounded(receiver / "HEAD", 1024)
    if not REF.fullmatch(head):
        raise ValueError("invalid receiver HEAD")
    (destination / "HEAD").write_bytes(head)
    packed = receiver / "packed-refs"
    if packed.exists() or packed.is_symlink():
        (destination / "packed-refs").write_bytes(bounded(packed, 256 * 1024))
    for index, source in enumerate(refs.rglob("*"), 1):
        if source.is_symlink() or index > 512:
            raise ValueError("unsupported reference storage layout")
        target = destination / "refs" / source.relative_to(refs)
        if source.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            content = bounded(source, 1024)
            if not REF.fullmatch(content):
                raise ValueError("invalid loose receiver ref")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)


def scoped(workspace, entry):
    if entry.is_absolute():
        raise ValueError("entry must be relative to the authorized workspace")
    source = (workspace / entry).resolve(strict=True)
    if not source.is_relative_to(workspace):
        raise ValueError("entry must be inside the authorized workspace")
    return source


def verify(runtime, bundle, receiver):
    contents = bounded(bundle, LIMIT)
    header, _, pack = contents.partition(b"\n\n")
    if (not header.startswith(b"# v2 git bundle\n") or len(header) > 64 * 1024
            or len(pack) < 32 or not pack.startswith(b"PACK")):
        raise ValueError("expected a bounded v2 Git bundle with a pack payload")
    prerequisites = [line[1:41] for line in header.split(b"\n")[1:] if line.startswith(b"-")]
    with tempfile.TemporaryDirectory(prefix="f1-git-bundle-") as scratch:
        root = Path(scratch)
        approved = root / "runtime"
        stage_runtime(runtime, approved)
        receiving = root / "receiver.git"
        (receiving / "objects").mkdir(parents=True)
        (receiving / "refs").mkdir()
        (receiving / "config").write_text("[core]\n\tbare = true\n\trepositoryformatversion = 0\n", encoding="utf-8")
        stage_objects(receiver, receiving / "objects")
        stage_refs(receiver, receiving)
        snapshot = root / "handoff.bundle"
        snapshot.write_bytes(contents)
        command = [
            *sandbox_runtime(approved), "--ro-bind", str(receiving), "/repo",
            "--ro-bind", str(snapshot), "/input/handoff.bundle", "--chdir", "/repo",
            "/tool/git", "--no-pager", "-c", "core.hooksPath=/dev/null",
            "-c", "protocol.allow=never", "--git-dir=/repo",
        ]
        run = isolated(command, "bundle", "verify", "/input/handoff.bundle")
        result = {"version": VERSION, "prerequisites": len(prerequisites)}
        if run.returncode:
            if (b"Repository lacks these prerequisite commits" in run.stderr
                    or b"but are not connected to the repository's history" in run.stderr):
                return 1, {"status": "missing-prerequisites", **result}
            raise ValueError(f"the isolated Git bundle verifier failed (exit {run.returncode})")
        if prerequisites:
            # Native verification can pass when objects exist but receiver refs cannot reach them.
            history = isolated(command, "rev-list", f"--max-count={HISTORY_LIMIT + 1}", "--all")
            if history.returncode:
                raise ValueError("the isolated receiver history walk failed")
            reached = history.stdout.splitlines()
            if len(reached) > HISTORY_LIMIT:
                raise ValueError("receiver history exceeds the traversal limit")
            if not set(prerequisites).issubset(reached):
                return 1, {"status": "unreachable-prerequisites", **result}
    return 0, {"status": "passed", **result}


def isolated(command, *args):
    return subprocess.run([*command, *args], stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=15, check=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--receiver", required=True, type=Path, help="relative SHA-1 Git directory")
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        code, result = verify(args.runtime.resolve(strict=True), scoped(workspace, args.bundle),
                              scoped(workspace, args.receiver))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    print(json.dumps(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
