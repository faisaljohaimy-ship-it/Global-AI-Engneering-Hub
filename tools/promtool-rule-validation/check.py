"""Check one local Prometheus alerting or recording rule file without starting a server.

SPDX-License-Identifier: MIT
"""

import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import stat
import subprocess


VERSION = "3.16.0"
BINARY_BYTES = 121754908
BINARY_SHA256 = "a3c953f444da51b0f1198a11e136715a522bbe003c288b7c27e5007be3780267"
MAX_RULES = 128 * 1024
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
DIR_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
RULE_COUNT = re.compile(rb"^  SUCCESS: ([0-9]+) rules found$", re.MULTILINE)
RULE_LOCATION = re.compile(rb"^([1-9][0-9]*):([1-9][0-9]*):", re.MULTILINE)
YAML_LOCATION = re.compile(rb"^  line ([1-9][0-9]*):", re.MULTILINE)


def open_regular(path):
    path = path.absolute()
    if ".." in path.parts or len(path.parts) < 2:
        raise ValueError("a parent-free file path is required")
    directory = os.open(path.anchor, DIR_FLAGS)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, DIR_FLAGS, dir_fd=directory)
            os.close(directory)
            directory = child
        stream = os.fdopen(os.open(path.name, FILE_FLAGS, dir_fd=directory), "rb")
    finally:
        os.close(directory)
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        stream.close()
        raise ValueError("a single regular file is required")
    return stream


def source_bytes(workspace, source):
    if source.is_absolute() or ".." in source.parts or source.suffix not in (".yml", ".yaml"):
        raise ValueError("select a relative YAML file inside the approved workspace")
    with open_regular(workspace / source) as stream:
        data = stream.read(MAX_RULES + 1)
    if not 0 < len(data) <= MAX_RULES or b"\x00" in data:
        raise ValueError("expected a bounded UTF-8 YAML snapshot")
    data.decode("utf-8", errors="strict")
    return data


def verified_result(binary, rules):
    with open_regular(binary) as runtime:
        info = os.fstat(runtime.fileno())
        read_only_mount = os.fstatvfs(runtime.fileno()).f_flag & os.ST_RDONLY
        if info.st_size != BINARY_BYTES or info.st_mode & 0o022 or (info.st_mode & 0o200 and not read_only_mount):
            raise ValueError("the promised executable must be the reviewed read-only release")
        if file_digest(runtime, "sha256").hexdigest() != BINARY_SHA256:
            raise ValueError("executable fingerprint mismatch")
        descriptor = runtime.fileno()
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
            "--ro-bind", f"/proc/self/fd/{descriptor}", "/promtool", "--chdir", "/tmp",
            "--", "/promtool", "check", "rules", "--lint=none",
        ]
        return subprocess.run(command, input=rules, capture_output=True,
                              timeout=20, check=False, pass_fds=(descriptor,))


def receipt(result):
    if not result.stdout.startswith(b"Checking standard input\n"):
        raise ValueError("Promtool did not complete the isolated rule check")
    count = RULE_COUNT.search(result.stdout)
    if result.returncode == 0 and count and not result.stderr:
        return {"status": "passed", "version": VERSION, "rules": int(count[1])}
    if result.returncode != 1 or not result.stderr.startswith(b"  FAILED:"):
        raise ValueError("unrecognized Promtool rule response")
    report = {"status": "invalid", "version": VERSION, "diagnostic": "rule-validation"}
    rule = RULE_LOCATION.search(result.stderr)
    yaml = YAML_LOCATION.search(result.stderr)
    if b"could not parse expression:" in result.stderr:
        report["diagnostic"] = "promql-syntax"
    elif b"yaml:" in result.stderr:
        report["diagnostic"] = "rule-yaml"
    if rule:
        report["rule_line"] = int(rule[1])
    elif yaml:
        report["rule_line"] = int(yaml[1])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--promtool", required=True, type=Path)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    try:
        result = receipt(verified_result(args.promtool, source_bytes(args.workspace, args.source)))
    except (OSError, UnicodeError, ValueError, subprocess.SubprocessError):
        print(json.dumps({"status": "refused", "reason": "scope or reviewed runtime unavailable"}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return int(result["status"] == "invalid")


if __name__ == "__main__":
    raise SystemExit(main())
