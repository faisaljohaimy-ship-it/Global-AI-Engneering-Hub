"""Compare the detected content MIME type of one bounded artifact with an expected type."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


VERSION = "1:5.46-5"
MIME = re.compile(r"[a-z0-9][a-z0-9.+-]*/[a-z0-9][a-z0-9.+-]*")
RUNTIME = {
    "file": (27_200, "879067e624a6547de9e2a8492378ca2db500e066d71a34764ad9fe0d4eac953d"),
    "libmagic.so.1": (182_504, "325da9f3233b9e19d7695b767b0f8b4489a77b7c7ef941109c833cc2a55e8e57"),
    "magic.mgc": (10_353_312, "23e4e113bd1e43940d079f9f8a9a105ce7b99321c917623808701eac99cb81af"),
}


def read_regular(path, limit):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("Expected a regular, bounded input file.")
        content = file.read(limit + 1)
    if len(content) > limit:
        raise ValueError("The input exceeded its byte limit while reading it.")
    return content


def classify(runtime, content):
    with tempfile.TemporaryDirectory(prefix="f1-mime-contract-") as folder:
        root = Path(folder)
        for name, (size, digest) in RUNTIME.items():
            data = read_regular(runtime / name, size)
            if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("The file executable, libmagic, or magic database differs from the reviewed runtime.")
            (root / name).write_bytes(data)
        binary = root / "file"
        binary.chmod(0o500)
        (root / "artifact").write_bytes(content)
        result = subprocess.run(
            [binary, "-b", "--mime-type", "-m", "magic.mgc", "--", "artifact"], cwd=root,
            env={"HOME": folder, "LANG": "C.UTF-8", "LD_LIBRARY_PATH": folder},
            capture_output=True, text=True, timeout=10, check=False,
        )
    observed = result.stdout.strip()
    if result.returncode != 0 or not MIME.fullmatch(observed):
        raise ValueError("The reviewed file runtime did not return a valid MIME type.")
    return observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True, help="Reviewed Debian amd64 runtime directory")
    parser.add_argument("--expect", required=True, help="Expected MIME type")
    parser.add_argument("artifact", type=Path)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        artifact = workspace / args.artifact
        parent = artifact.parent.resolve(strict=True)
        if args.artifact.is_absolute() or not parent.is_relative_to(workspace):
            raise ValueError("Expected a relative artifact within the approved workspace.")
        if not MIME.fullmatch(args.expect):
            raise ValueError("Specify a MIME type such as image/png.")
        content = read_regular(parent / artifact.name, 4 * 1024 * 1024)
        observed = classify(args.runtime, content)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    matched = observed == args.expect
    print(json.dumps({"matched": matched, "observed": observed, "expected": args.expect,
                      "bytes": len(content), "version": VERSION}, sort_keys=True))
    return 0 if matched else 1


if __name__ == "__main__":
    raise SystemExit(main())
