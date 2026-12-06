"""Check one authorized text file against one explicit EditorConfig policy."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


VERSION = "4.0.2"
BINARY_BYTES = 5_595_296
BINARY_SHA256 = "8f9e46a6a341e2ea7b01ee25ed7fb6d1efdcc2078e7502c769a609408a37dfb7"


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
    path = (workspace / entry).resolve(strict=True)
    if not path.is_relative_to(workspace):
        raise ValueError("input must be inside the authorized workspace")
    return path


def review(binary, policy, candidate):
    executable = bounded(binary, BINARY_BYTES)
    if len(executable) != BINARY_BYTES or sha256(executable).hexdigest() != BINARY_SHA256:
        raise ValueError("checker does not match the reviewed Linux x86_64 release")
    if candidate.name == ".editorconfig":
        raise ValueError("a candidate named .editorconfig can override the selected policy")
    if policy.name != ".editorconfig" or not candidate.is_relative_to(policy.parent):
        raise ValueError("candidate must be separate from and under the selected .editorconfig")
    policy_text = bounded(policy, 32 * 1024)
    source = bounded(candidate, 64 * 1024)
    policy_text.decode("utf-8")
    source.decode("utf-8")
    if b"\0" in source or b"\0" in policy_text:
        raise ValueError("policy and candidate must be UTF-8 text without NUL bytes")
    if b"editorconfig-checker-disable" in source:
        raise ValueError("inline checker-disable directives are outside this audit's scope")
    relative = candidate.relative_to(policy.parent)
    with tempfile.TemporaryDirectory(prefix="f1-editorconfig-") as scratch, tempfile.TemporaryFile() as program:
        root = Path(scratch)
        project = root / "project"
        project.mkdir()
        slot = project / relative
        slot.parent.mkdir(parents=True, exist_ok=True)
        slot.write_bytes(source)
        (project / ".editorconfig").write_bytes(policy_text)
        config = root / "config.json"
        config.write_text("{}\n", encoding="utf-8")
        program.write(executable)
        fd = program.fileno()
        common = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--setenv", "HOME", "/tmp",
            "--perms", "0555", "--ro-bind-data", str(fd), "/tool/ec",
            "--ro-bind", str(config), "/tool/config.json", "--ro-bind", str(project), "/input",
            "--chdir", "/input", "/tool/ec", "-no-color", "-ignore-defaults", "-config", "/tool/config.json",
        ]
        program.seek(0)
        selection = subprocess.run([*common, "-dry-run", "--", relative.as_posix()],
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                   timeout=10, check=False, pass_fds=(fd,))
        if selection.returncode or selection.stdout.splitlines() != [relative.as_posix()]:
            raise ValueError("the checker did not select exactly the authorized text file")
        program.seek(0)
        run = subprocess.run([*common, "-format", "gcc", "--", relative.as_posix()],
                             stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=10, check=False, pass_fds=(fd,))
    diagnostic = re.compile(re.escape(relative.as_posix()) + r":(\d+):(\d+): error: (.+)")
    findings = [
        {"line": int(line), "column": int(column), "message": message}
        for line, column, message in diagnostic.findall(run.stdout + run.stderr)
    ]
    if run.returncode not in {0, 1} or (run.returncode and not findings):
        raise ValueError(f"the isolated EditorConfig checker failed (exit {run.returncode})")
    return {"findings": len(findings), "diagnostics": findings[:100]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--entry", required=True, type=Path)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        result = review(args.binary, scoped(workspace, args.policy), scoped(workspace, args.entry))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    passed = result["findings"] == 0
    print(json.dumps({"version": VERSION, "status": "passed" if passed else "text-findings", **result}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
