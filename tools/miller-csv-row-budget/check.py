"""Count records in one bounded CSV export and check its row budget."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess


EXECUTABLE_SHA256 = "b9bd23f699801e3d1fd095d6b4b2eb773d3b8cbca25533f247ba22baf8fc790c"
INPUT_LIMIT = 1024 * 1024


def csv_bytes(workspace, entry):
    candidate = workspace / entry
    if entry.is_absolute() or entry.suffix != ".csv" or not candidate.parent.resolve(strict=True).is_relative_to(workspace):
        raise ValueError("Select a relative .csv file in the authorized workspace.")
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    with os.fdopen(os.open(candidate, flags), "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > INPUT_LIMIT:
            raise ValueError("Expected a regular CSV file within the size limit.")
        content = source.read(INPUT_LIMIT + 1)
    if not content or len(content) > INPUT_LIMIT:
        raise ValueError("Expected a nonempty CSV file of at most one MiB.")
    return content


def record_count(executable, content):
    if not executable.is_file():
        raise ValueError("Expected a regular Miller executable.")
    with executable.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != EXECUTABLE_SHA256:
            raise ValueError("Miller executable does not match the pinned build.")
    command = [
        "bwrap", "--unshare-all", "--die-with-parent", "--clearenv", "--dev", "/dev", "--tmpfs", "/tmp",
        "--ro-bind", str(executable), "/mlr", "/mlr", "--norc", "--csv", "count",
    ]
    result = subprocess.run(command, input=content, capture_output=True, timeout=15, check=False)
    lines = result.stdout.splitlines()
    if result.returncode or len(lines) != 2 or lines[0] != b"count" or not lines[1].isdigit():
        raise ValueError("Miller could not count the CSV. Check the header and record structure.")
    return int(lines[1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--miller", required=True, type=Path)
    parser.add_argument("--max-rows", required=True, type=int)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    if not 0 <= args.max_rows <= 1_000_000:
        parser.error("The row budget must be between 0 and 1,000,000.")
    try:
        content = csv_bytes(args.workspace.resolve(strict=True), args.csv)
        count = record_count(args.miller.resolve(strict=True), content)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    within_budget = count <= args.max_rows
    print(json.dumps({"rows": count, "max_rows": args.max_rows, "within_budget": within_budget}))
    return 0 if within_budget else 1


if __name__ == "__main__":
    raise SystemExit(main())
