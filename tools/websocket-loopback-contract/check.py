"""Check a bounded synthetic WebSocket echo inside a private loopback namespace."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys


VERSION = "17.4"
WHEEL_SIZE = 212900
WHEEL_SHA256 = "c6bd2c9781915592b209160d0f017d4c7c82ad53075e6b0c24d2a89299e7f9e9"
PYTHON_SHA256 = "fa67443527ed9647f760d807e2a38f26340757123e643c4639cf273ed15d5ea7"
INPUT_LIMIT = 2048


def read_regular(path, limit):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as source:
        attributes = os.fstat(source.fileno())
        if not stat.S_ISREG(attributes.st_mode) or attributes.st_nlink != 1 or not 0 < attributes.st_size <= limit:
            raise ValueError("expected a separately stored bounded regular file")
        data = source.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise ValueError("file exceeds its byte bound")
    return data


def reviewed_interpreter():
    prefix = Path(sys.base_prefix).resolve(strict=True)
    interpreter = Path(sys._base_executable).resolve(strict=True)
    if not interpreter.is_relative_to(prefix) or prefix in (Path("/"), Path("/usr")):
        raise ValueError("expected an isolated CPython prefix")
    with interpreter.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != PYTHON_SHA256:
            raise ValueError("interpreter does not match reviewed CPython")
    return prefix, interpreter


def evaluate(wheel, raw):
    artifact = read_regular(wheel, WHEEL_SIZE)
    if len(artifact) != WHEEL_SIZE or hashlib.sha256(artifact).hexdigest() != WHEEL_SHA256:
        raise ValueError("artifact does not match the reviewed websockets wheel")
    prefix, interpreter = reviewed_interpreter()
    worker = Path(__file__).resolve().with_name("worker.py")
    with os.fdopen(os.memfd_create("websockets-reviewed-wheel"), "w+b") as staged:
        staged.write(artifact)
        staged.seek(0)
        fd = staged.fileno()
        command = [
            "/usr/bin/prlimit", "--cpu=4:4", "--as=536870912:536870912",
            "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", str(prefix), str(prefix), "--ro-bind-data", str(fd), "/tool/websockets.whl",
            "--ro-bind", str(worker), "/tool/worker.py", "--proc", "/proc", "--dir", "/empty",
            "--setenv", "HOME", "/empty", "--setenv", "F1_WEBSOCKET_PARENT_NETNS",
            os.readlink("/proc/self/ns/net"), "--chdir", "/empty", "--remount-ro", "/",
            "--", str(interpreter), "-I", "-S", "-B", "/tool/worker.py",
        ]
        completed = subprocess.run(command, input=raw, capture_output=True, check=False, timeout=8,
                                   pass_fds=(fd,), env={"PATH": "/usr/bin:/bin"})
    if completed.returncode == 2 and not completed.stdout and not completed.stderr:
        raise ValueError("fixture does not fit the bounded WebSocket echo schema")
    if completed.returncode or completed.stderr or not 0 < len(completed.stdout) <= 1024:
        raise ValueError("isolated WebSocket echo did not produce a bounded result")
    report = json.loads(completed.stdout)
    shape = {"version", "expected", "actual", "payload_bytes", "server_limit_bytes", "close_code", "loopback_only", "upgrade_status"}
    if (not isinstance(report, dict) or set(report) != shape or report["version"] != VERSION
            or report["loopback_only"] is not True or report["server_limit_bytes"] != 32
            or report["upgrade_status"] != 101
            or type(report["payload_bytes"]) is not int or not 1 <= report["payload_bytes"] <= 64
            or report["expected"] not in ("echo", "oversize")
            or (report["actual"], report["close_code"]) not in (("echo", 1000), ("oversize", 1009))):
        raise ValueError("isolated WebSocket report is inconsistent")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.fixture.parts != (args.fixture.name,) or args.fixture.suffix != ".json":
            raise ValueError("expected one JSON file directly below the authorized workspace")
        root = args.workspace.resolve(strict=True)
        report = evaluate(args.wheel, read_regular(root / args.fixture.name, INPUT_LIMIT))
    except (OSError, subprocess.TimeoutExpired):
        report = {"status": "refused", "reason": "scoped input or isolated runtime is unavailable"}
        code = 2
    except ValueError as error:
        report = {"status": "refused", "reason": str(error)}
        code = 2
    else:
        matches = report["actual"] == report["expected"]
        report["status"] = "matched" if matches else "echo-expectation-mismatch"
        code = int(not matches)
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
