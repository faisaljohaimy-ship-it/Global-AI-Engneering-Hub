"""Compare approved installed Python metadata with an exact name/version inventory."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


VERSION = "26.3"
WHEEL_BYTES = 1_950_951
WHEEL_SHA256 = "f3b60b20ffaadd4415ed7957212a38ac63fa4c5fa375bd0f4a797777940fad13"
DIST_INFO = re.compile(r"[A-Za-z0-9_.+-]{1,160}\.dist-info")
PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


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
    source = (workspace / entry).resolve(strict=True)
    if not source.is_relative_to(workspace):
        raise ValueError("entry must be inside the authorized workspace")
    return source


def normalize(pairs):
    normalized = {}
    for name, version in pairs:
        if not isinstance(name, str) or not PACKAGE.fullmatch(name):
            raise ValueError("invalid package name in metadata")
        key = re.sub(r"[-_.]+", "-", name).lower()
        if key in normalized or not isinstance(version, str) or not 1 <= len(version) <= 128:
            raise ValueError("duplicate package name or invalid version")
        normalized[key] = version
    return normalized


def inspect(wheel, site):
    artifact = bounded(wheel, WHEEL_BYTES)
    if len(artifact) != WHEEL_BYTES or sha256(artifact).hexdigest() != WHEEL_SHA256:
        raise ValueError("wheel does not match the reviewed pip release")
    base = Path(sys.base_prefix).resolve(strict=True)
    interpreter = Path(sys._base_executable).resolve(strict=True)
    if base == Path("/") or not interpreter.is_relative_to(base) or not interpreter.is_file():
        raise ValueError("the reviewed Python base installation is unavailable")
    directories = sorted(path for path in site.iterdir() if path.name.endswith(".dist-info"))
    if len(directories) > 100:
        raise ValueError("site directory exceeds the 100-distribution limit")
    with tempfile.TemporaryDirectory(prefix="f1-pip-site-") as snapshot, tempfile.TemporaryFile() as pip:
        pip.write(artifact)
        pip.seek(0)
        pip_fd = pip.fileno()
        for directory in directories:
            if directory.is_symlink() or not directory.is_dir() or not DIST_INFO.fullmatch(directory.name):
                raise ValueError("expected a regular .dist-info directory")
            target = Path(snapshot) / directory.name
            target.mkdir()
            (target / "METADATA").write_bytes(bounded(directory / "METADATA", 64 * 1024))
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--tmpfs", "/tmp", "--setenv", "HOME", "/tmp",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", str(base), str(base), "--ro-bind-data", str(pip_fd), "/tool/pip.whl",
            "--ro-bind", snapshot, "/input/site", "--setenv", "PYTHONPATH", "/tool/pip.whl",
            "--setenv", "PIP_CONFIG_FILE", "/dev/null",
            str(interpreter), "-B", "-P", "-S", "-m", "pip", "--isolated",
            "--disable-pip-version-check", "inspect", "--path", "/input/site",
        ]
        run = subprocess.run(command, cwd="/", stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, timeout=15, check=False, pass_fds=(pip_fd,))
    if run.returncode:
        raise ValueError(f"the isolated pip inspector failed (exit {run.returncode})")
    data = json.loads(run.stdout)
    if data.get("version") != "1" or data.get("pip_version") != VERSION or len(data["installed"]) != len(directories):
        raise ValueError("pip did not describe the complete installed metadata inventory")
    return normalize((entry["metadata"]["name"], entry["metadata"]["version"]) for entry in data["installed"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--site", required=True, type=Path, help="relative authorized site-packages directory")
    parser.add_argument("--expected", required=True, type=Path, help="relative JSON package name/version mapping")
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        expected = json.loads(bounded(scoped(workspace, args.expected), 32 * 1024), object_pairs_hook=normalize)
        if not isinstance(expected, dict):
            raise ValueError("expected inventory must be one name/version mapping")
        observed = inspect(args.wheel, scoped(workspace, args.site))
    except (KeyError, OSError, RecursionError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    differences = {
        "missing": sorted(expected.keys() - observed.keys()),
        "unexpected": sorted(observed.keys() - expected.keys()),
        "changed": [name for name in sorted(expected.keys() & observed.keys()) if expected[name] != observed[name]],
    }
    passed = not any(differences.values())
    print(json.dumps({"status": "passed" if passed else "inventory-findings", "version": VERSION,
                      "installed": dict(sorted(observed.items())), **differences}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
