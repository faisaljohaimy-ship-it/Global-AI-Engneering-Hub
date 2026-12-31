"""Check one authorized Dockerfile with the reviewed offline Hadolint policy."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryFile


VERSION = "2.15.1"
BINARY_BYTES = 55_661_096
BINARY_SHA256 = "c7187db94eeeeca956519a6af171adc31453941a1e777961f6e680f697c8c507"
INPUT_LIMIT = 32 * 1024
REPORT_LIMIT = 512 * 1024
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
LEVELS = {"error", "warning", "info", "style"}


def fixture_bytes(workspace, entry):
    if entry.is_absolute() or not entry.parts or ".." in entry.parts:
        raise ValueError("expected a relative Dockerfile in the authorized workspace")
    directory = os.open(workspace, DIRECTORY_FLAGS)
    try:
        for part in entry.parts[:-1]:
            child = os.open(part, DIRECTORY_FLAGS, dir_fd=directory)
            os.close(directory)
            directory = child
        with os.fdopen(os.open(entry.name, FILE_FLAGS, dir_fd=directory), "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                raise ValueError("expected an independently stored regular Dockerfile")
            data = stream.read(INPUT_LIMIT + 1)
    finally:
        os.close(directory)
    if not 1 <= len(data) <= INPUT_LIMIT:
        raise ValueError("Dockerfile is empty or exceeds 32 KiB")
    data.decode("utf-8")
    if b"\0" in data:
        raise ValueError("Dockerfile must be UTF-8 without NUL bytes")
    return data


def copy_binary(binary, payload):
    digest = sha256()
    with os.fdopen(os.open(binary, FILE_FLAGS), "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size != BINARY_BYTES:
            raise ValueError("unexpected Linux amd64 Hadolint release size")
        remaining = BINARY_BYTES
        while remaining:
            block = stream.read(min(remaining, 1024 * 1024))
            if not block:
                raise ValueError("Hadolint changed during the verified copy")
            payload.write(block)
            digest.update(block)
            remaining -= len(block)
        if stream.read(1) or digest.hexdigest() != BINARY_SHA256:
            raise ValueError("Hadolint digest does not match the reviewed release")
    payload.seek(0)


def findings(report):
    try:
        rows = json.loads(report)
        if not isinstance(rows, list):
            raise ValueError
        result = []
        for row in rows:
            rule, level, line, column = (row[key] for key in ("code", "level", "line", "column"))
            if (not isinstance(rule, str) or not re.fullmatch(r"(DL|SC)[0-9]{4}", rule)
                    or level not in LEVELS or type(line) is not int or type(column) is not int
                    or line < 1 or column < 1):
                raise ValueError
            result.append({"rule": rule, "level": level, "line": line, "column": column})
    except (KeyError, TypeError, ValueError, RecursionError) as error:
        raise ValueError("the isolated linter produced an unexpected report") from error
    return result


def lint(binary, fixture):
    with TemporaryFile() as artifact, TemporaryFile() as report:
        copy_binary(binary, artifact)
        descriptor = artifact.fileno()
        command = [
            "/usr/bin/prlimit", "--cpu=4:4", "--as=1073741824:1073741824",
            "--fsize=67108864:67108864", "/usr/bin/bwrap",
            "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dir", "/isolated", "--perms", "0555", "--ro-bind-data", str(descriptor), "/tool/hadolint",
            "--remount-ro", "/", "--setenv", "HOME", "/isolated", "--chdir", "/", "--",
            "/tool/hadolint", "--no-color", "--disable-ignore-pragma", "--format", "json",
            "--failure-threshold", "style", "-",
        ]
        run = subprocess.run(
            command, input=fixture, stdout=report, stderr=subprocess.DEVNULL, timeout=8,
            pass_fds=(descriptor,), check=False, env={"PATH": "/usr/bin:/bin"},
        )
        report.seek(0)
        data = report.read(REPORT_LIMIT + 1)
    if run.returncode not in (0, 1) or len(data) > REPORT_LIMIT:
        raise ValueError("the isolated linter did not return a bounded report")
    rules = findings(data)
    if bool(run.returncode) != bool(rules):
        raise ValueError("native status disagrees with the reported rules")
    return run.returncode, {
        "status": "clean" if run.returncode == 0 else "findings",
        "version": VERSION, "findings": rules,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hadolint", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--dockerfile", required=True, type=Path)
    args = parser.parse_args()
    try:
        code, result = lint(args.hadolint, fixture_bytes(args.workspace.resolve(strict=True), args.dockerfile))
    except (OSError, subprocess.TimeoutExpired):
        code, result = 2, {"status": "refused", "reason": "could not read the scoped input or run Hadolint in isolation"}
    except UnicodeDecodeError:
        code, result = 2, {"status": "refused", "reason": "Dockerfile must be UTF-8 without NUL bytes"}
    except ValueError as error:
        code, result = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
