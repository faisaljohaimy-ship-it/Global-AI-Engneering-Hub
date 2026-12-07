"""Review one pkg-config package against an exact private metadata contract."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


VERSION = "3.0.11"
BINARY_BYTES = 158_328
BINARY_SHA256 = "9bffdd1e0b6f181051cb0aea4a48673e4efc12ea29bd3c26f0d64d6fd717f73d"
PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}")


def bounded(path, maximum):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as handle:
        metadata = os.fstat(handle.fileno())
        if not stat.S_ISREG(metadata.st_mode) or not 1 <= metadata.st_size <= maximum:
            raise ValueError("expected a bounded regular file")
        data = handle.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("input exceeds its byte limit")
    return data


def scoped(workspace, entry):
    if entry.is_absolute():
        raise ValueError("entry must be relative to the authorized workspace")
    source = (workspace / entry).resolve(strict=True)
    if not source.is_relative_to(workspace):
        raise ValueError("input must be inside the authorized workspace")
    return source


def unique_mapping(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("contract repeats a JSON object key")
    return result


def contract(path):
    expected = json.loads(bounded(path, 32 * 1024), object_pairs_hook=unique_mapping)
    if not isinstance(expected, dict) or set(expected) != {"package", "version", "requires", "requires_private"}:
        raise ValueError("contract must specify package, version, requires and requires_private")
    if (not isinstance(expected["package"], str) or not PACKAGE.fullmatch(expected["package"])
            or not isinstance(expected["version"], str) or not 1 <= len(expected["version"]) <= 128):
        raise ValueError("contract contains an invalid package name or version")
    for key in ("requires", "requires_private"):
        rows = expected[key]
        if (not isinstance(rows, list) or len(rows) > 64
                or not all(isinstance(row, str) and 1 <= len(row) <= 128 for row in rows)):
            raise ValueError("contract requirements must be bounded lists of strings")
        expected[key] = sorted(rows)
    return expected


def review(binary, directory, expected):
    executable = bounded(binary, BINARY_BYTES)
    if len(executable) != BINARY_BYTES or sha256(executable).hexdigest() != BINARY_SHA256:
        raise ValueError("pkgconf executable does not match the reviewed Linux x86_64 build")
    paths = sorted(directory.iterdir())
    if not 1 <= len(paths) <= 32:
        raise ValueError("private metadata directory must contain 1–32 .pc files")
    with tempfile.TemporaryDirectory(prefix="f1-pkgconf-") as folder, tempfile.TemporaryFile() as program:
        for source in paths:
            if source.suffix != ".pc" or not PACKAGE.fullmatch(source.stem):
                raise ValueError("expected named .pc files only")
            contents = bounded(source, 32 * 1024)
            if b"\0" in contents:
                raise ValueError("pkg-config metadata must not contain NUL bytes")
            contents.decode("utf-8")
            (Path(folder) / source.name).write_bytes(contents)
        program.write(executable)
        descriptor = program.fileno()
        common = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--tmpfs", "/tmp", "--setenv", "HOME", "/tmp",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--perms", "0555", "--ro-bind-data", str(descriptor), "/tool/pkgconf",
            "--ro-bind", folder, "/pc", "--chdir", "/pc", "--setenv", "PKG_CONFIG_PATH", "/pc",
            "--setenv", "PKG_CONFIG_LIBDIR", "/pc", "/tool/pkgconf", "--env-only",
        ]
        observed = {"package": expected["package"]}
        for mode, key in (("--static", "resolved"), ("--modversion", "version"),
                          ("--print-requires", "requires"), ("--print-requires-private", "requires_private")):
            flags = [mode, "--exists"] if key == "resolved" else [mode]
            program.seek(0)
            run = subprocess.run([*common, *flags, expected["package"]], stdin=subprocess.DEVNULL,
                                 capture_output=True, text=True, timeout=10, check=False,
                                 pass_fds=(descriptor,))
            if key == "resolved" and run.returncode == 1 and not run.stderr:
                return 1, {"status": "requirements-unavailable", **observed}
            if run.returncode:
                raise ValueError(f"the isolated pkgconf query failed ({mode}, exit {run.returncode})")
            if key == "version":
                observed[key] = run.stdout.strip()
            elif key != "resolved":
                observed[key] = sorted(line.strip() for line in run.stdout.splitlines() if line.strip())
    passed = expected == observed
    return (0 if passed else 1), {
        "status": "passed" if passed else "metadata-findings", "observed": observed, "expected": expected,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--contract", required=True, type=Path)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        expected = contract(scoped(workspace, args.contract))
        code, result = review(args.binary, scoped(workspace, args.directory), expected)
    except (OSError, RecursionError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    print(json.dumps({"version": VERSION, **result}))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
