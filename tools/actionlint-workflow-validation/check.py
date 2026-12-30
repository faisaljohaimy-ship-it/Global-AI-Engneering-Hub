"""Statically check one authorized GitHub Actions workflow in an empty sandbox.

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


VERSION = "1.7.12"
BINARY_BYTES = 6074530
BINARY_SHA256 = "c872d6db8c6bf83a8eaa704fc93999f027d55dffbc63b8a6abdccb47df5f4cd4"
MAX_WORKFLOW = 128 * 1024
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
DIR_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
CODE = re.compile(r"[a-z0-9][a-z0-9-]{0,79}")

YAML_LINE_BREAK = re.compile(r"\r\n|[\r\n\x85\u2028\u2029]")
DOCUMENT_MARKER = re.compile(r"^(---|\.\.\.)(?=$|[ \t])")


class WorkflowDocumentError(ValueError):
    """The snapshot exceeds the single YAML document scope."""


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


def require_one_document(text):
    """Reject boundaries a first-document-only decoder would otherwise ignore."""
    started = False
    ended = False
    for line in YAML_LINE_BREAK.split(text.removeprefix("\ufeff")):
        if line.startswith("\ufeff"):
            raise WorkflowDocumentError
        content = line.lstrip(" \t")
        if not content or content.startswith("#"):
            continue
        if ended:
            raise WorkflowDocumentError
        marker = DOCUMENT_MARKER.match(line)
        if marker:
            if marker[1] == "---":
                if started:
                    raise WorkflowDocumentError
                started = True
            else:
                suffix = line[marker.end():].lstrip(" \t")
                if suffix and not suffix.startswith("#"):
                    raise WorkflowDocumentError
                ended = True
        elif line.startswith("%"):
            if started:
                raise WorkflowDocumentError
        else:
            started = True


def workflow_bytes(workspace, relative_path):
    if relative_path.is_absolute() or ".." in relative_path.parts or relative_path.suffix not in {".yml", ".yaml"}:
        raise ValueError("select a relative workflow YAML file inside the approved workspace")
    with open_regular(workspace / relative_path) as stream:
        data = stream.read(MAX_WORKFLOW + 1)
    if not 0 < len(data) <= MAX_WORKFLOW or b"\x00" in data:
        raise ValueError("expected a bounded UTF-8 workflow YAML snapshot")
    require_one_document(data.decode("utf-8", errors="strict"))
    return data


def native_check(binary, workflow):
    with open_regular(binary) as stream:
        info = os.fstat(stream.fileno())
        read_only_mount = os.fstatvfs(stream.fileno()).f_flag & os.ST_RDONLY
        if info.st_size != BINARY_BYTES or info.st_mode & 0o022 or (info.st_mode & 0o200 and not read_only_mount):
            raise ValueError("expected the reviewed read-only executable")
        if file_digest(stream, "sha256").hexdigest() != BINARY_SHA256:
            raise ValueError("executable fingerprint mismatch")
        descriptor = stream.fileno()
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--chdir", "/tmp",
            "--ro-bind", f"/proc/self/fd/{descriptor}", "/actionlint",
            "--", "/actionlint", "-shellcheck=", "-pyflakes=", "-color=false", "-format", "{{json .}}", "-",
        ]
        return subprocess.run(command, input=workflow, capture_output=True, timeout=15,
                              check=False, pass_fds=(descriptor,))


def receipt(result):
    if result.returncode not in (0, 1) or result.stderr:
        raise ValueError("actionlint could not complete the isolated check")
    data = json.loads(result.stdout)
    if not isinstance(data, list) or (result.returncode == 1) != bool(data):
        raise ValueError("unexpected actionlint diagnostic response")
    findings = []
    for item in data[:32]:
        code, line, column = item["kind"], item["line"], item["column"]
        if (
            not isinstance(code, str) or not CODE.fullmatch(code)
            or type(line) is not int or line < 1 or type(column) is not int or column < 1
        ):
            raise ValueError("invalid actionlint diagnostic coordinates")
        findings.append({"code": code, "line": line, "column": column})
    return {
        "status": "invalid" if data else "passed", "version": VERSION,
        "diagnostic_count": len(data), "diagnostics": findings,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--actionlint", type=Path, required=True)
    parser.add_argument("workflow", type=Path)
    args = parser.parse_args()
    try:
        data = workflow_bytes(args.workspace, args.workflow)
        result = receipt(native_check(args.actionlint, data))
    except WorkflowDocumentError:
        print(json.dumps({"status": "refused", "reason": "expected one YAML document"}))
        return 2
    except (OSError, ValueError, subprocess.SubprocessError, KeyError, TypeError):
        print(json.dumps({"status": "refused", "reason": "scope or reviewed runtime unavailable"}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return int(result["status"] == "invalid")


if __name__ == "__main__":
    raise SystemExit(main())
