"""Check formatting of one authorized Bazel BUILD file with pinned Buildifier."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryFile


VERSION = "10.2.0"
REVISION = "82285db8e1af42013d863701e44735b1e07bdefe"
BINARY_BYTES = 10_125_846
BINARY_SHA256 = "470844069d710d0b7740e55007071c63e4d00be89a833dce5d1a91790e84dc28"
INPUT_LIMIT = 16 * 1024
OUTPUT_LIMIT = 256 * 1024
READ_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
CONTROL_COMMENT = re.compile(rb"#[^\r\n]*\bbuildifier[ \t]*:", re.IGNORECASE)


def read_fixture(workspace, filename):
    if filename not in ("BUILD", "BUILD.bazel"):
        raise ValueError("select BUILD or BUILD.bazel at the authorized root")
    directory = os.open(workspace, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with os.fdopen(os.open(filename, READ_FILE, dir_fd=directory), "rb") as file:
            metadata = os.fstat(file.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                raise ValueError("select an independently stored regular BUILD file")
            data = file.read(INPUT_LIMIT + 1)
    finally:
        os.close(directory)
    if not 1 <= len(data) <= INPUT_LIMIT:
        raise ValueError("BUILD file is empty or exceeds 16 KiB")
    data.decode("utf-8")
    if b"\0" in data:
        raise ValueError("BUILD file must be UTF-8 without NUL bytes")
    if CONTROL_COMMENT.search(data):
        raise ValueError("the fixed format policy refuses Buildifier control markers")
    return data


def copy_binary(binary, payload):
    with os.fdopen(os.open(binary, READ_FILE), "rb") as file:
        metadata = os.fstat(file.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size != BINARY_BYTES:
            raise ValueError("size does not match the reviewed Linux amd64 release")
        data = file.read(BINARY_BYTES + 1)
    if sha256(data).hexdigest() != BINARY_SHA256:
        raise ValueError("digest does not match the reviewed Buildifier release")
    payload.write(data)
    payload.seek(0)


def format_build(binary, filename, fixture):
    with TemporaryFile() as artifact, TemporaryFile() as output, TemporaryFile() as errors:
        copy_binary(binary, artifact)
        descriptor = artifact.fileno()
        command = [
            "/usr/bin/prlimit", "--cpu=4:4", "--as=2147483648:2147483648",
            "--fsize=16777216:16777216", "/usr/bin/bwrap",
            "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dir", "/isolated", "--perms", "0555", "--ro-bind-data", str(descriptor), "/tool/buildifier",
            "--remount-ro", "/", "--setenv", "HOME", "/isolated", "--setenv", "GOMAXPROCS", "1",
            "--chdir", "/", "--", "/tool/buildifier", "-config=off", "-type=build",
            "-lint=off", "-mode=fix", f"-path={filename}",
        ]
        result = subprocess.run(
            command, input=fixture, stdout=output, stderr=errors, timeout=8, pass_fds=(descriptor,),
            check=False, env={"PATH": "/usr/bin:/bin"},
        )
        if result.returncode == 1:
            errors.seek(0)
            diagnostic = errors.read(256)
            location = re.match(rb"BUILD(?:\.bazel)?:([1-9][0-9]*):", diagnostic)
            if location:
                return 2, {"status": "refused", "reason": "Buildifier rejected BUILD syntax", "line": int(location[1])}
        output.seek(0)
        canonical = output.read(OUTPUT_LIMIT + 1)
        if result.returncode or errors.tell() or len(canonical) > OUTPUT_LIMIT:
            raise ValueError("isolated Buildifier did not return a bounded clean result")
    status = {
        "status": "matched" if fixture == canonical else "drift",
        "version": VERSION,
        "source_revision": REVISION,
        "canonical_sha256": sha256(canonical).hexdigest(),
    }
    if fixture == canonical:
        return 0, status
    for index, (actual, expected) in enumerate(zip(fixture, canonical)):
        if actual != expected:
            break
    else:
        index = min(len(fixture), len(canonical))
    status["first_difference_line"] = fixture.count(b"\n", 0, index) + 1
    return 1, status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--buildifier", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--build-file", required=True)
    args = parser.parse_args()
    try:
        fixture = read_fixture(args.workspace, args.build_file)
        code, report = format_build(args.buildifier, args.build_file, fixture)
    except (OSError, subprocess.TimeoutExpired):
        code, report = 2, {"status": "refused", "reason": "scoped input or isolated Buildifier unavailable"}
    except UnicodeDecodeError:
        code, report = 2, {"status": "refused", "reason": "BUILD file must be UTF-8 without NUL bytes"}
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
