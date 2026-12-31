"""Read the target inventory of one authorized standalone Ninja manifest."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


VERSION = "1.13.2"
BINARY_BYTES = 290_928
BINARY_SHA256 = "607e668f90dd6cd82e1a42ae572647ad1b1fd43063964295b9547836d8c15d99"
INCLUDE = re.compile(r"(?m)^[ \t]*(?:include|subninja)(?=[ \t$]|$)")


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


def scoped(workspace, entry, suffix):
    if entry.is_absolute():
        raise ValueError("entry must be relative to the authorized workspace")
    source = (workspace / entry).resolve(strict=True)
    if not source.is_relative_to(workspace) or source.suffix != suffix:
        raise ValueError("input must be inside the authorized workspace")
    return source


def inspect(binary, source):
    executable = bounded(binary, BINARY_BYTES)
    if len(executable) != BINARY_BYTES or sha256(executable).hexdigest() != BINARY_SHA256:
        raise ValueError("Ninja executable does not match the reviewed Linux x86_64 release")
    manifest = bounded(source, 128 * 1024)
    if b"\0" in manifest:
        raise ValueError("Ninja manifest must not contain NUL bytes")
    unfolded = re.sub(r"\$\r?\n[ \t]*", "", manifest.decode("utf-8"))
    if INCLUDE.search(unfolded):
        raise ValueError("only standalone manifests without include or subninja directives are supported")
    with tempfile.TemporaryFile() as program, tempfile.TemporaryFile() as buildfile:
        program.write(executable)
        program.seek(0)
        buildfile.write(manifest)
        buildfile.seek(0)
        binary_fd = program.fileno()
        build_fd = buildfile.fileno()
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--tmpfs", "/tmp", "--setenv", "HOME", "/tmp",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--perms", "0555", "--ro-bind-data", str(binary_fd), "/tool/ninja",
            "--ro-bind-data", str(build_fd), "/input/build.ninja", "--chdir", "/input",
            "/tool/ninja", "-f", "build.ninja", "-t", "targets", "all",
        ]
        run = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=12, check=False, pass_fds=(binary_fd, build_fd))
    if run.returncode:
        raise ValueError(f"the isolated Ninja target tool failed (exit {run.returncode})")
    names = []
    for line in run.stdout.splitlines():
        name, separator, _rule = line.rpartition(": ")
        if not name or not separator:
            raise ValueError("Ninja returned an unexpected target record")
        names.append(name)
    if len(names) > 256 or len(set(names)) != len(names):
        raise ValueError("Ninja returned too many targets or duplicate targets")
    return set(names)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--expected", required=True, type=Path)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        rows = json.loads(bounded(scoped(workspace, args.expected, ".json"), 32 * 1024))
        if (not isinstance(rows, list) or len(rows) > 256
                or not all(isinstance(item, str) and 1 <= len(item) <= 256 for item in rows)
                or len(set(rows)) != len(rows)):
            raise ValueError("inventory must contain at most 256 distinct target names")
        expected = set(rows)
        observed = inspect(args.binary, scoped(workspace, args.manifest, ".ninja"))
    except (OSError, RecursionError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    passed = expected == observed
    print(json.dumps({"status": "passed" if passed else "target-findings", "version": VERSION,
                      "targets": sorted(observed), "missing": sorted(expected - observed),
                      "unexpected": sorted(observed - expected)}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
