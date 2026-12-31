"""Check heading styles and an internal section-header relationship in a synthetic DOCX."""

import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys


VERSION = "1.2.0"
CPYTHON_SHA256 = "fa67443527ed9647f760d807e2a38f26340757123e643c4639cf273ed15d5ea7"
WHEELS = {
    "docx": ("python_docx-1.2.0-py3-none-any.whl", 252987,
             "3fd478f3250fbbbfd3b94fe1e985955737c145627498896a8a6bf81f4baf66c7"),
    "lxml": ("lxml-6.2.1-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl", 5114015,
             "dbddc40890ba9aa021709f81f74ece3af741cdcc49c2e385822c455695ad37d8"),
    "typing": ("typing_extensions-4.16.0-py3-none-any.whl", 45571,
               "481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8"),
}
READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def read_scoped(root, name, limit):
    with os.fdopen(os.open(root / name, READ_FLAGS), "rb") as handle:
        attributes = os.fstat(handle.fileno())
        if not stat.S_ISREG(attributes.st_mode) or attributes.st_nlink != 1 or not 1 <= attributes.st_size <= limit:
            raise ValueError("expected a separately stored regular file within its byte limit")
        data = handle.read(limit + 1)
    if not 1 <= len(data) <= limit:
        raise ValueError("file is empty or exceeds its byte limit")
    return data


def reviewed_interpreter():
    prefix = Path(sys.base_prefix).resolve(strict=True)
    interpreter = Path(sys._base_executable).resolve(strict=True)
    if not interpreter.is_relative_to(prefix) or prefix in (Path("/"), Path("/usr")):
        raise ValueError("expected the reviewed isolated CPython prefix")
    with interpreter.open("rb") as executable:
        if hashlib.file_digest(executable, "sha256").hexdigest() != CPYTHON_SHA256:
            raise ValueError("interpreter does not match the reviewed CPython executable")
    return prefix, interpreter


def reviewed_inputs(wheelhouse):
    for key, (filename, size, checksum) in WHEELS.items():
        data = read_scoped(wheelhouse, filename, size)
        if len(data) != size or hashlib.sha256(data).hexdigest() != checksum:
            raise ValueError("wheel digest does not match the reviewed package set")
        yield key, data


def probe(wheelhouse, raw):
    prefix, interpreter = reviewed_interpreter()
    worker = Path(__file__).resolve().with_name("worker.py")
    command = [
        "/usr/bin/prlimit", "--cpu=5:5", "--as=536870912:536870912",
        "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
        "--ro-bind", str(prefix), str(prefix), "--ro-bind", str(worker), "/tool/worker.py",
        "--tmpfs", "/stage", "--proc", "/proc", "--setenv", "HOME", "/stage",
        "--setenv", "F1_DOCX_PARENT_NETNS", os.readlink("/proc/self/ns/net"), "--chdir", "/stage",
    ]
    with ExitStack() as stack:
        handles = []
        for name, data in reviewed_inputs(wheelhouse):
            handle = stack.enter_context(os.fdopen(os.memfd_create(f"f1-docx-{name}"), "w+b"))
            handle.write(data)
            handle.seek(0)
            handles.append(handle.fileno())
            command.extend(["--ro-bind-data", str(handle.fileno()), f"/tool/{name}.whl"])
        command.extend(["--remount-ro", "/", "--", str(interpreter), "-I", "-S", "-B", "/tool/worker.py"])
        result = subprocess.run(command, input=raw, capture_output=True, pass_fds=handles, check=False,
                                timeout=9, env={"PATH": "/usr/bin:/bin"})
    if result.returncode == 2 and not result.stdout and not result.stderr:
        raise ValueError("fixture fields exceed the synthetic DOCX contract or its limits")
    if result.returncode or result.stderr or not 1 <= len(result.stdout) <= 1024:
        raise ValueError("isolated DOCX verifier did not produce a bounded result")
    report = json.loads(result.stdout)
    if (not isinstance(report, dict) or set(report) != {"version", "expected", "actual"}
            or report["version"] != VERSION):
        raise ValueError("isolated DOCX report failed validation")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.fixture.parts != (args.fixture.name,) or args.fixture.suffix != ".json":
            raise ValueError("expected one relative JSON file directly under the authorized workspace")
        workspace = args.workspace.resolve(strict=True)
        report = probe(args.wheelhouse.resolve(strict=True), read_scoped(workspace, args.fixture.name, 8192))
    except (OSError, subprocess.TimeoutExpired):
        report = {"status": "refused", "reason": "could not read scoped inputs or run the isolated verifier"}
        code = 2
    except ValueError as error:
        report = {"status": "refused", "reason": str(error)}
        code = 2
    else:
        matches = report["actual"] == report["expected"]
        report["status"] = "matched" if matches else "structure-mismatch"
        code = int(not matches)
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
