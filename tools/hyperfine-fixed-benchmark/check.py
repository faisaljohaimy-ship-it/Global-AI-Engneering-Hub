"""Verify Hyperfine trial counts for one fixed offline byte-count workload."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile


VERSION = "2.0.0"
HYPERFINE_SHA256 = "eaec69afd9cf7edb2ff1f84af0e8f2d47903f2f956301cd42a80b66a3f629296"
HYPERFINE_BYTES = 1_495_984
NATIVE = (
    ("/usr/bin/wc", "/tool/wc", "e8fe45a85ebdb0dade6dabf96f21dfd686c6414ff2a4a8980727076a5981d2af"),
    ("/lib/x86_64-linux-gnu/libc.so.6", "/lib/x86_64-linux-gnu/libc.so.6",
     "9792e3cbb541c8f44c7acf5f14f4022ea62998ecc787d326bed4d8b6547dfd92"),
    ("/lib64/ld-linux-x86-64.so.2", "/lib64/ld-linux-x86-64.so.2",
     "c8438e4fde1934e61c88311633f00949ff645d5c04cdb8671fa3d78164d2f307"),
)
FIXTURE = b"0123456789abcdef" * 256
COMMAND = "/tool/wc -c /fixture/input"
WORKLOAD = "fixed-byte-count"
READ_FILE = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW


def bounded_file(path, limit, directory=None, *, single_link=True):
    with os.fdopen(os.open(path, READ_FILE, dir_fd=directory), "rb") as file:
        metadata = os.fstat(file.fileno())
        if (not stat.S_ISREG(metadata.st_mode) or not 1 <= metadata.st_size <= limit
                or (single_link and metadata.st_nlink != 1)):
            raise ValueError("expected one bounded regular file")
        data = file.read(limit + 1)
    if not 1 <= len(data) <= limit:
        raise ValueError("file exceeds the reviewed bound")
    return data


def distinct_keys(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("duplicate JSON fixture key")
    return values


def settings(workspace, fixture):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.json", fixture):
        raise ValueError("select one JSON fixture directly under the authorized root")
    directory = os.open(workspace, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        options = json.loads(bounded_file(fixture, 512, directory).decode("utf-8"), object_pairs_hook=distinct_keys)
    finally:
        os.close(directory)
    if not isinstance(options, dict) or set(options) != {"runs", "expected_runs"}:
        raise ValueError("fixture requires only runs and expected_runs")
    if not all(type(value) is int and 2 <= value <= 6 for value in options.values()):
        raise ValueError("runs and expected_runs must be integers from 2 to 6")
    return options["runs"], options["expected_runs"]


def mount_bytes(stack, command, data, destination, mode):
    file = stack.enter_context(TemporaryFile())
    file.write(data)
    file.seek(0)
    descriptor = file.fileno()
    command.extend(("--perms", mode, "--ro-bind-data", str(descriptor), destination))
    return descriptor


def measure(binary, runs):
    artifact = bounded_file(binary, HYPERFINE_BYTES)
    if len(artifact) != HYPERFINE_BYTES or sha256(artifact).hexdigest() != HYPERFINE_SHA256:
        raise ValueError("Hyperfine does not match the reviewed static release")
    options = [
        "/usr/bin/prlimit", "--cpu=4:4", "--as=536870912:536870912", "--fsize=8388608:8388608",
        "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
    ]
    with TemporaryDirectory(prefix="f1-hyperfine-") as output, ExitStack() as stack:
        descriptors = [mount_bytes(stack, options, artifact, "/tool/hyperfine", "0555")]
        for source, destination, digest in NATIVE:
            data = bounded_file(Path(source).resolve(strict=True), 8 * 1024 * 1024, single_link=False)
            if sha256(data).hexdigest() != digest:
                raise ValueError("the fixed command or native library differs from its reviewed SHA-256")
            descriptors.append(mount_bytes(stack, options, data, destination, "0555"))
        descriptors.append(mount_bytes(stack, options, FIXTURE, "/fixture/input", "0444"))
        result = subprocess.run(
            [*options, "--bind", output, "/output", "--dev-bind", "/dev/null", "/dev/null",
             "--remount-ro", "/", "--setenv", "HOME", "/nonexistent", "--setenv", "LC_ALL", "C",
             "--chdir", "/", "--", "/tool/hyperfine", "--shell=none", "--runs", str(runs), "--warmup", "0",
             "--style", "none", "--output", "null", "--export-json", "/output/report.json",
             "--command-name", WORKLOAD, "--", COMMAND],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            pass_fds=descriptors, check=False, timeout=8, env={"PATH": "/usr/bin:/bin"},
        )
        if result.returncode:
            raise ValueError("the fixed isolated benchmark did not complete")
        return bounded_file(Path(output) / "report.json", 64 * 1024)


def observed_count(report, runs):
    try:
        payload = json.loads(report)
        if payload["schema_version"] != 2 or payload["metadata"]["hyperfine_version"] != VERSION:
            raise ValueError
        if payload["primary_metric"] != "time_wall_clock":
            raise ValueError
        result, = payload["results"]
        if result["name"] != WORKLOAD or result["command"] != COMMAND:
            raise ValueError
        measurements = result["measurements"]
        if not isinstance(measurements, list) or len(measurements) != runs:
            raise ValueError
        for measurement in measurements:
            sample = measurement["time_wall_clock"]
            value = sample["value"]
            if (type(value) not in (int, float) or not isfinite(value) or value < 0
                    or sample["unit"] != "second" or type(measurement["exit_code"]) is not int
                    or measurement["exit_code"] != 0):
                raise ValueError
        if result["summary"]["time_wall_clock"]["count"] != runs:
            raise ValueError
    except (KeyError, TypeError, ValueError, ArithmeticError, RecursionError) as error:
        raise ValueError("Hyperfine exported an inconsistent benchmark report") from error
    return len(measurements)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hyperfine", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("fixture")
    args = parser.parse_args()
    try:
        requested, expected = settings(args.workspace, args.fixture)
        observed = observed_count(measure(args.hyperfine, requested), requested)
    except (OSError, subprocess.TimeoutExpired, RecursionError):
        code, result = 2, {"status": "refused", "reason": "scoped fixture or isolated runtime unavailable"}
    except ValueError as error:
        code, result = 2, {"status": "refused", "reason": str(error)}
    else:
        code = int(observed != expected)
        result = {"status": "mismatch" if code else "matched", "version": VERSION, "workload": WORKLOAD,
                  "requested_runs": requested, "observed_runs": observed, "expected_runs": expected,
                  "fixture_bytes": len(FIXTURE)}
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
