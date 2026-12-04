"""Check a local Git repository's largest reachable blob against a byte budget."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess


EXECUTABLE_SHA256 = "af0f34cd4adaa462098db6014f8c806fb2321656a351217552c4af147570b778"


def max_blob(executable, repository):
    metadata = repository / ".git"
    if metadata.is_symlink() or not metadata.is_dir() or (metadata / "objects/info/alternates").exists():
        raise ValueError("Select a local checkout with a self-contained .git directory.")
    if not executable.is_file():
        raise ValueError("Expected a regular git-sizer executable.")
    with executable.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != EXECUTABLE_SHA256:
            raise ValueError("git-sizer executable does not match the pinned build.")
    command = [
        "bwrap", "--unshare-all", "--die-with-parent", "--clearenv", "--dev", "/dev", "--tmpfs", "/tmp",
        "--ro-bind", "/usr", "/usr", "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
        "--ro-bind", str(executable), "/git-sizer", "--ro-bind", str(metadata), "/repo/.git", "--chdir", "/repo",
        "--setenv", "PATH", "/usr/bin", "--setenv", "HOME", "/tmp", "--setenv", "GIT_CONFIG_NOSYSTEM", "1",
        "--setenv", "GIT_OPTIONAL_LOCKS", "0", "--setenv", "GIT_NO_REPLACE_OBJECTS", "1",
        "--setenv", "GIT_NO_LAZY_FETCH", "1", "/git-sizer", "--json", "--json-version=2",
    ]
    result = subprocess.run(command, capture_output=True, timeout=25, check=False)
    if result.returncode:
        raise ValueError("git-sizer did not complete. Verify the repository and pinned runtime.")
    report = json.loads(result.stdout)
    largest = report.get("maxBlobSize", {}).get("value")
    if type(largest) is not int or largest < 0:
        raise ValueError("git-sizer did not return an integer largest-blob metric.")
    return largest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, type=Path)
    parser.add_argument("--git-sizer", required=True, type=Path)
    parser.add_argument("--max-blob-bytes", required=True, type=int)
    args = parser.parse_args()
    if args.max_blob_bytes < 0:
        parser.error("The byte budget must be nonnegative.")
    try:
        size = max_blob(args.git_sizer.resolve(strict=True), args.repository.resolve(strict=True))
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    within_budget = size <= args.max_blob_bytes
    print(json.dumps({"largest_blob_bytes": size, "max_blob_bytes": args.max_blob_bytes, "within_budget": within_budget}))
    return 0 if within_budget else 1


if __name__ == "__main__":
    raise SystemExit(main())
