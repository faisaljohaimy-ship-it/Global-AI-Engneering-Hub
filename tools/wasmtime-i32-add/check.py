"""Check wrapping i32 addition in a generated no-import WebAssembly module."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


VERSION = "48.0.11"
MAX_FIXTURE = 1024
I32_MIN, I32_MAX = -(2 ** 31), 2 ** 31 - 1
MODULE = """(module
  (func (export "add_i32") (param i32 i32) (result i32)
    local.get 0
    local.get 1
    i32.add))
"""
WASI_FLAGS = "cli=n,preview0=n,nn=n,threads=n,http=n,config=n,keyvalue=n,tls=n,p3=n,inherit-env=n,inherit-stdin=n"
WASM_FLAGS = (
    "fuel=64,all-proposals=n,component-model=n,max-memories=0,max-tables=0,max-instances=1,"
    "unknown-imports-default=n,unknown-imports-trap=n"
)
RUNTIME_MANIFEST = Path(__file__).with_name("runtime-lock.json")


def distinct_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("repeated fixture key")
        result[key] = value
    return result


def load_values(workspace, path):
    parts = path.parts
    if path.is_absolute() or not parts or ".." in parts or path.suffix != ".json":
        raise ValueError("expected a relative arithmetic fixture under the authorized workspace")
    directories = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(workspace, directories)
    try:
        for name in parts[:-1]:
            child = os.open(name, directories, dir_fd=directory)
            os.close(directory)
            directory = child
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(parts[-1], flags, dir_fd=directory), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FIXTURE:
                raise ValueError("expected a single-link regular fixture up to 1024 bytes")
            content = source.read(MAX_FIXTURE + 1)
    finally:
        os.close(directory)
    if len(content) > MAX_FIXTURE:
        raise ValueError("fixture grew beyond 1024 bytes")
    values = json.loads(content.decode("utf-8"), object_pairs_hook=distinct_keys)
    if not isinstance(values, dict) or set(values) != {"left", "right", "expected"}:
        raise ValueError("expected only left, right and expected signed i32 integers")
    if any(type(value) is not int or not I32_MIN <= value <= I32_MAX for value in values.values()):
        raise ValueError("arithmetic fixture values must be signed i32 integers")
    return values


def copy_verified_executable(engine, destination, expected):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(engine, flags), "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != expected["bytes"]:
            raise ValueError("expected the reviewed Wasmtime executable")
        content = source.read(expected["bytes"] + 1)
    if len(content) != expected["bytes"] or hashlib.sha256(content).hexdigest() != expected["sha256"]:
        raise ValueError("Wasmtime executable digest mismatch")
    destination.write_bytes(content)
    destination.chmod(0o500)


def evaluate(values, engine):
    manifest = json.loads(RUNTIME_MANIFEST.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="wasmtime-i32-") as folder:
        stage = Path(folder)
        executable = stage / "wasmtime"
        copy_verified_executable(engine, executable, manifest["executable"])
        module = stage / "add.wat"
        module.write_text(MODULE, encoding="utf-8")
        args = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--clearenv",
                "--ro-bind", executable, "/tool/wasmtime", "--ro-bind", module, "/fixture/add.wat"]
        for library in manifest["host_libraries"]:
            source = Path(library["source"])
            if hashlib.sha256(source.read_bytes()).hexdigest() != library["sha256"]:
                raise ValueError("host native library digest mismatch")
            args.extend(("--ro-bind", source, library["guest"]))
        args.extend((
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--chdir", "/tmp",
            "--setenv", "HOME", "/tmp", "--",
            "/tool/wasmtime", "run", "-S", WASI_FLAGS, "-W", WASM_FLAGS,
            "--invoke", "add_i32", "--", "/fixture/add.wat", str(values["left"]), str(values["right"]),
        ))
        result = subprocess.run(
            args, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=8,
        )
    output = result.stdout.strip()
    if result.returncode or not re.fullmatch(r"-?[0-9]{1,10}", output):
        raise ValueError("the reviewed Wasmtime invocation did not return one signed i32 result")
    actual = int(output)
    if not I32_MIN <= actual <= I32_MAX:
        raise ValueError("the reviewed Wasmtime invocation returned an out-of-range result")
    matches = actual == values["expected"]
    return (0 if matches else 1), {
        "status": "passed" if matches else "arithmetic-mismatch",
        "version": VERSION,
        "type": "i32",
        "export": "add_i32",
        "actual": actual,
        "expected": values["expected"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("engine", type=Path)
    args = parser.parse_args()
    try:
        code, result = evaluate(load_values(args.workspace, args.fixture), args.engine)
    except (OSError, RecursionError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
