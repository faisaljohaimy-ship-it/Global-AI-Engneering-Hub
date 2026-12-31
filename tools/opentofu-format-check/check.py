"""Check the canonical OpenTofu format of one approved HCL fixture."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile


VERSION = "1.13.11"
MAX_HCL_BYTES = 32 * 1024
RUNTIME_BYTES = 114_192_544
RUNTIME_SHA256 = "932936976b1de05f122dd3ead932364280a1078d0cc960345646d3656c9251a6"
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
BWRAP = "/usr/bin/bwrap"


def read_fixture(workspace, name):
    if name.is_absolute() or name.suffix != ".tf" or ".." in name.parts:
        raise ValueError("provide a relative .tf fixture within the authorized workspace")
    descriptor = os.open(workspace, DIRECTORY_FLAGS)
    try:
        for directory in name.parts[:-1]:
            following = os.open(directory, DIRECTORY_FLAGS, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = following
        source = os.open(name.name, FILE_FLAGS, dir_fd=descriptor)
    finally:
        os.close(descriptor)
    with os.fdopen(source, "rb") as handle:
        metadata = os.fstat(handle.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or not 1 <= metadata.st_size <= MAX_HCL_BYTES:
            raise ValueError("provide a nonempty, independently stored regular .tf fixture of at most 32 KiB")
        contents = handle.read(MAX_HCL_BYTES + 1)
    if not 1 <= len(contents) <= MAX_HCL_BYTES:
        raise ValueError("HCL input exceeded its read limit")
    try:
        contents.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("HCL fixture must be UTF-8") from error
    return contents


def stage_runtime(source, target):
    digest = sha256()
    remaining = RUNTIME_BYTES
    with os.fdopen(os.open(source, FILE_FLAGS), "rb") as original:
        metadata = os.fstat(original.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size != RUNTIME_BYTES:
            raise ValueError("OpenTofu executable size does not match the reviewed Linux x86-64 release")
        with target.open("xb") as staged:
            while remaining:
                chunk = original.read(min(remaining, 1024 * 1024))
                if not chunk:
                    raise ValueError("OpenTofu executable changed during the verified copy")
                digest.update(chunk)
                staged.write(chunk)
                remaining -= len(chunk)
            if original.read(1) or digest.hexdigest() != RUNTIME_SHA256:
                raise ValueError("OpenTofu executable digest does not match the reviewed release")
    target.chmod(0o500)


def check(contents, runtime):
    with tempfile.TemporaryDirectory(prefix="f1-opentofu-fmt-") as scratch:
        executable = Path(scratch) / "tofu"
        stage_runtime(runtime / "tofu", executable)
        run = subprocess.run(
            [BWRAP, "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
             "--dir", "/work", "--ro-bind", str(executable), "/tool/tofu",
             "--remount-ro", "/", "--setenv", "HOME", "/work",
             "--setenv", "CHECKPOINT_DISABLE", "1", "--setenv", "TF_IN_AUTOMATION", "1",
             "--setenv", "GOMAXPROCS", "1", "--setenv", "LC_ALL", "C",
             "--chdir", "/work", "/tool/tofu", "fmt", "-check", "-no-color", "-write=false",
             "-list=false", "-"],
            input=contents, capture_output=True, timeout=8, check=False,
        )
    if run.returncode == 0 and not (run.stdout or run.stderr):
        status = "formatted"
    elif run.returncode == 3 and not (run.stdout or run.stderr):
        status = "formatting-required"
    elif run.returncode == 2 and b"Error:" in run.stderr and not run.stderr.startswith(b"bwrap:"):
        status = "invalid-hcl"
    else:
        raise ValueError(f"the isolated OpenTofu formatter could not run (exit {run.returncode})")
    return int(run.returncode != 0), {
        "status": status, "version": VERSION, "native_exit": run.returncode,
        "hcl_sha256": sha256(contents).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path, help="directory containing reviewed tofu binary")
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    args = parser.parse_args()
    try:
        contents = read_fixture(args.workspace.resolve(strict=True), args.fixture)
        code, result = check(contents, args.runtime.resolve(strict=True))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    print(json.dumps(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
