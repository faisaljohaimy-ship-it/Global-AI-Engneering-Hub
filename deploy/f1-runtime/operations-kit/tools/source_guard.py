#!/usr/bin/env python3
"""Verify the reviewed runtime bytes without relaxing Git safe-directory policy."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

PIN = "c3055ab0234bc19c8510acffc8cf71811538ecfc"
KIT = Path(__file__).resolve().parents[1]


def clean_env():
    return {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1"}


def git(source, *args):
    result = subprocess.run(["git", "--no-lazy-fetch", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
                             "-C", str(source), *args], env=clean_env(), capture_output=True,
                            timeout=60, check=True)
    return result.stdout


def check_source(source, checkout=False, require_root=False):
    source = Path(source).absolute()
    if source.is_symlink() or not source.is_dir():
        raise ValueError("source must be a real directory, not a symlink")
    pins = json.loads((KIT / "reference/runtime-pins.json").read_text())
    for name, digest in pins["files"].items():
        path = source / name
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("source file must be regular and single-link: " + name)
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("reviewed source mismatch: " + name)
    observed = None
    checked = len(pins["files"])
    if checkout:
        observed = git(source, "rev-parse", "HEAD").decode().strip()
        if observed != PIN:
            raise ValueError("checkout HEAD is not the reviewed release commit")
        tree = git(source, "ls-tree", "-r", "-z", PIN)
        names = set()
        for row in tree.split(b"\0"):
            if not row:
                continue
            left, raw = row.split(b"\t", 1)
            mode, kind, oid = left.decode().split()
            name = raw.decode()
            if mode not in ("100644", "100755") or kind != "blob":
                raise ValueError("unsupported source entry: " + name)
            path = source / name
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("nonregular source entry: " + name)
            data = path.read_bytes()
            actual = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
            if actual != oid:
                raise ValueError("tracked source differs from pinned Git object: " + name)
            names.add(name)
        for parent, dirs, files in os.walk(source):
            if Path(parent) == source:
                dirs[:] = [d for d in dirs if d != ".git"]
            for name in dirs:
                if (Path(parent) / name).is_symlink():
                    raise ValueError("source contains a directory symlink")
            for name in files:
                relative = (Path(parent) / name).relative_to(source).as_posix()
                if relative not in names:
                    raise ValueError("untracked source file: " + relative)
        checked = len(names)
    if require_root:
        for parent in [source, *source.parents]:
            info = parent.lstat()
            if info.st_uid != 0 or info.st_mode & 0o022:
                raise ValueError("source ancestry must be root-owned and not group/world writable")
        for parent, dirs, files in os.walk(source):
            for name in [*dirs, *files]:
                path = Path(parent) / name
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                    raise ValueError("source must be root-owned, immutable to f1: " + str(path))
    return {"expected_commit": PIN, "observed_git_commit": observed, "version": "0.2.3",
            "files_checked": checked, "scope": "complete checkout" if checkout else "runtime dependency pins"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--checkout", action="store_true")
    p.add_argument("--require-root", action="store_true")
    a = p.parse_args()
    try:
        print(json.dumps(check_source(a.source, a.checkout, a.require_root), sort_keys=True))
        return 0
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print("SOURCE CHECK FAILED: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
