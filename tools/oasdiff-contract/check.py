"""Compare a pair of reviewed, standalone OpenAPI JSON contracts locally."""

import argparse
from hashlib import file_digest
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory


VERSION = "1.41.0"
BINARY_SHA256 = "1a41643084d339164fb5e4f8afdd775115671a18e8af85b347ee853df811049b"
BINARY_BYTES = 19648672
MAX_SPEC_BYTES = 256 * 1024


def spec_bytes(workspace, filename):
    source = (workspace / filename).resolve(strict=True)
    if not source.is_relative_to(workspace):
        raise ValueError("contract is outside the authorized workspace")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_SPEC_BYTES or source.suffix != ".json":
            raise ValueError("expected a regular .json contract file up to 256 KiB")
        data = file.read(MAX_SPEC_BYTES + 1)
        if len(data) > MAX_SPEC_BYTES:
            raise ValueError("contract grew beyond the 256 KiB limit")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help=f"Reviewed Linux x86_64 oasdiff {VERSION} binary")
    parser.add_argument("workspace", type=Path)
    parser.add_argument("base", type=Path)
    parser.add_argument("revision", type=Path)
    args = parser.parse_args()

    try:
        binary = args.binary.resolve(strict=True)
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(binary, flags), "rb") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size != BINARY_BYTES:
                raise ValueError(f"expected the verified oasdiff {VERSION} binary")
            if file_digest(file, "sha256").hexdigest() != BINARY_SHA256:
                raise ValueError(f"expected the verified oasdiff {VERSION} binary")
        workspace = args.workspace.resolve(strict=True)
        base = spec_bytes(workspace, args.base)
        revision = spec_bytes(workspace, args.revision)
        with TemporaryDirectory(prefix="gaie-oasdiff-") as temp:
            temporary = Path(temp)
            (temporary / "base.json").write_bytes(base)
            (temporary / "revision.json").write_bytes(revision)
            result = subprocess.run(
                [binary, "breaking", "--allow-external-refs=false", "--fail-on", "WARN",
                 "--format", "json", "base.json", "revision.json"],
                cwd=temporary,
                env={"HOME": temp, "LANG": "C.UTF-8"},
                timeout=5,
                check=False,
            )
        if result.returncode not in (0, 1):
            parser.error("oasdiff could not compare the provided contracts")
        return result.returncode
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
