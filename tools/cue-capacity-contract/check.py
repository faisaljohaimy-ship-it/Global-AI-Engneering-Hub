"""Check replica bounds and aggregate CPU budget in one local JSON plan."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile


VERSION = "0.18.0"
BINARY_BYTES = 25_788_576
BINARY_SHA256 = "602b58e9e6573f5b0523dd7584027341ce70c6d397b75cb8b50913f4c008e296"
MAX_DOCUMENT_BYTES = 32 * 1024
CONTRACT = b"""
#Capacity: {
    minReplicas: int & >=1 & <=1000
    maxReplicas: int & >=minReplicas & <=1000
    cpuPerReplicaMcpu: int & >=1 & <=100000
    cpuBudgetMcpu: int & >=(maxReplicas * cpuPerReplicaMcpu) & <=100000000
}
"""


def read_regular(path, limit):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as handle:
        metadata = os.fstat(handle.fileno())
        if not stat.S_ISREG(metadata.st_mode) or not 1 <= metadata.st_size <= limit:
            raise ValueError("expected a bounded regular file")
        data = handle.read(limit + 1)
    if not 1 <= len(data) <= limit:
        raise ValueError("input size exceeded the limit")
    return data


def unique_mapping(pairs):
    mapping = dict(pairs)
    if len(mapping) != len(pairs):
        raise ValueError("JSON plan contains a duplicate key")
    return mapping


def snapshot(handle, data):
    handle.write(data)
    handle.seek(0)
    return handle.fileno()


def review(binary, workspace, entry):
    executable = read_regular(binary, BINARY_BYTES)
    if len(executable) != BINARY_BYTES or sha256(executable).hexdigest() != BINARY_SHA256:
        raise ValueError("CUE executable does not match the reviewed Linux x86_64 release")
    if entry.is_absolute():
        raise ValueError("entry must be relative to the authorized workspace")
    path = (workspace / entry).resolve(strict=True)
    if not path.is_relative_to(workspace) or path.suffix != ".json":
        raise ValueError("entry must be a JSON file inside the authorized workspace")
    source = read_regular(path, MAX_DOCUMENT_BYTES)
    plan = json.loads(source, object_pairs_hook=unique_mapping)
    if not isinstance(plan, dict):
        raise ValueError("plan must be one JSON object")
    normalized = json.dumps(plan, allow_nan=False).encode("utf-8")

    with (tempfile.TemporaryFile() as program, tempfile.TemporaryFile() as schema,
          tempfile.TemporaryFile() as candidate):
        cue_fd = snapshot(program, executable)
        schema_fd = snapshot(schema, CONTRACT)
        data_fd = snapshot(candidate, normalized)
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
            "--setenv", "HOME", "/tmp", "--setenv", "CUE_REGISTRY", "none",
            "--setenv", "CUE_CACHE_DIR", "/tmp/cue-cache", "--setenv", "GOMAXPROCS", "2",
            "--perms", "0555", "--ro-bind-data", str(cue_fd), "/tool/cue",
            "--ro-bind-data", str(schema_fd), "/input/contract.cue",
            "--ro-bind-data", str(data_fd), "/input/plan.json", "--chdir", "/input",
            "/tool/cue", "vet", "-c", "-d", "#Capacity", "contract.cue", "plan.json",
        ]
        run = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=15, check=False, pass_fds=(cue_fd, schema_fd, data_fd))
    if run.returncode == 0:
        return 0, {"status": "passed", "version": VERSION}
    if run.returncode == 1 and run.stderr and not run.stderr.startswith("bwrap:"):
        return 1, {"status": "capacity-findings", "version": VERSION, "diagnostics": run.stderr.splitlines()[:12]}
    raise ValueError(f"the isolated CUE verifier failed (exit {run.returncode})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--entry", required=True, type=Path)
    args = parser.parse_args()
    try:
        code, result = review(args.binary, args.workspace.resolve(strict=True), args.entry)
    except (OSError, RecursionError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    print(json.dumps(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
