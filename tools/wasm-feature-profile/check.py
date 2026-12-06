"""Validate a scoped WebAssembly binary against a fixed reference-types profile."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile


VERSION = "1.0.42"
MAX_BINARY = 512 * 1024
RUNTIME = {
    "wasm-validate": (
        1_401_096,
        "6b722ed0df68204cfc7a8effdf1fc2ddeac2d184bd211cdf7fdfa5f9d49d3eb5",
        "/tool/wasm-validate",
    ),
    "ld-linux-x86-64.so.2": (
        225_672,
        "8642358c60bdf4579911381070c69cc7b1a447809b73d483ce799c4421609d21",
        "/lib64/ld-linux-x86-64.so.2",
    ),
    "libc.so.6": (
        1_995_216,
        "cc7377e8816cefadbb4ee083f5387f67a4a883d90bc273160842a6ac075af662",
        "/lib/x86_64-linux-gnu/libc.so.6",
    ),
    "libm.so.6": (
        977_112,
        "6d567d53e895273ca14a1f9dc164fc6c8d39aed2f60aa46a733c2784228915f3",
        "/lib/x86_64-linux-gnu/libm.so.6",
    ),
    "libgcc_s.so.1": (
        182_856,
        "30c61ab012a4241bed033725a09b61f5fdd3bb7df95ee852d0b096520524c7af",
        "/lib/x86_64-linux-gnu/libgcc_s.so.1",
    ),
    "libstdc++.so.6": (
        2_497_768,
        "972bb2a18b71140dab0240f8a1f68ab3fb1d56bcd4c4f824a91b70888faf5a00",
        "/lib/x86_64-linux-gnu/libstdc++.so.6",
    ),
}
FEATURE_PROFILES = {"allow-reference-types": (), "forbid-reference-types": ("--disable-reference-types",)}


def bounded(path, maximum):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as handle:
        metadata = os.fstat(handle.fileno())
        if not stat.S_ISREG(metadata.st_mode) or not 1 <= metadata.st_size <= maximum:
            raise ValueError("expected a bounded regular file")
        contents = handle.read(maximum + 1)
    if len(contents) > maximum:
        raise ValueError("input exceeded the byte limit")
    return contents


def scoped_module(workspace, entry):
    if entry.is_absolute() or entry.suffix != ".wasm":
        raise ValueError("module must be a relative .wasm file")
    source = (workspace / entry).resolve(strict=True)
    if not source.is_relative_to(workspace):
        raise ValueError("module must be inside the authorized workspace")
    return bounded(source, MAX_BINARY)


def validate(runtime, contents, profile):
    with tempfile.TemporaryDirectory(prefix="f1-wasm-validate-") as folder:
        scratch = Path(folder)
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
            "--setenv", "HOME", "/tmp", "--setenv", "LC_ALL", "C",
        ]
        for file, (size, digest, destination) in RUNTIME.items():
            data = bounded(runtime / file, size)
            if len(data) != size or sha256(data).hexdigest() != digest:
                raise ValueError(f"runtime component does not match the review: {file}")
            staged = scratch / file
            staged.write_bytes(data)
            staged.chmod(0o500 if file in {"wasm-validate", "ld-linux-x86-64.so.2"} else 0o400)
            command.extend(["--ro-bind", str(staged), destination])
        module = scratch / "module.wasm"
        module.write_bytes(contents)
        command.extend([
            "--ro-bind", str(module), "/input/module.wasm", "--chdir", "/input",
            "/tool/wasm-validate", *FEATURE_PROFILES[profile], "/input/module.wasm",
        ])
        run = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=12, check=False)
    result = {"version": VERSION, "profile": profile}
    if run.returncode == 0:
        return 0, {"status": "accepted", **result}
    diagnostics = [line.strip()[:400] for line in run.stderr.decode("utf-8", errors="replace").splitlines()
                   if "error:" in line and not line.startswith("bwrap:")]
    if run.returncode == 1 and diagnostics:
        return 1, {"status": "rejected", **result, "diagnostics": diagnostics[:10]}
    raise ValueError(f"the isolated validator could not run (exit {run.returncode})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--module", required=True, type=Path)
    parser.add_argument("--profile", required=True, choices=FEATURE_PROFILES)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        contents = scoped_module(workspace, args.module)
        code, result = validate(args.runtime.resolve(strict=True), contents, args.profile)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    print(json.dumps(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
