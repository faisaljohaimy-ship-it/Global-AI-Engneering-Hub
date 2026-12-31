"""Check a pair of standalone Protocol Buffer files for wire compatibility."""

import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory


VERSION = "1.76.0"
BINARY_SHA256 = "a5207dc47826c273d84ce310b803e802c44d5de7d00e999ab3f240905696a0b8"
BINARY_BYTES = 50593952
MAX_PROTO_BYTES = 128 * 1024
WIRE_CONFIG = "version: v2\nbreaking:\n  use:\n    - WIRE\n"
FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def proto_bytes(workspace, filename):
    source = (workspace / filename).resolve(strict=True)
    if not source.is_relative_to(workspace):
        raise ValueError("input is outside the authorized workspace")
    with os.fdopen(os.open(source, FLAGS), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_PROTO_BYTES or source.suffix != ".proto":
            raise ValueError("expected a regular .proto file up to 128 KiB")
        content = file.read(MAX_PROTO_BYTES + 1)
        if len(content) > MAX_PROTO_BYTES:
            raise ValueError("file grew beyond the 128 KiB limit")
    return content


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help=f"Reviewed Linux x86_64 Buf {VERSION} binary")
    parser.add_argument("workspace", type=Path)
    parser.add_argument("base", type=Path)
    parser.add_argument("revision", type=Path)
    args = parser.parse_args()

    try:
        binary = args.binary.resolve(strict=True)
        with os.fdopen(os.open(binary, FLAGS), "rb") as file:
            info = os.fstat(file.fileno())
            if (
                not stat.S_ISREG(info.st_mode) or info.st_size != BINARY_BYTES
                or file_digest(file, "sha256").hexdigest() != BINARY_SHA256
            ):
                raise ValueError(f"expected the verified Buf {VERSION} binary")
        workspace = args.workspace.resolve(strict=True)
        base = proto_bytes(workspace, args.base)
        revision = proto_bytes(workspace, args.revision)

        with TemporaryDirectory(prefix="gaie-buf-") as temp:
            directory = Path(temp)
            for name, data in (("base", base), ("revision", revision)):
                folder = directory / name
                folder.mkdir()
                (folder / "item.proto").write_bytes(data)
                (folder / "buf.yaml").write_text(WIRE_CONFIG, encoding="utf-8")
            report = subprocess.run(
                [binary, "breaking", "revision", "--against", "base", "--disable-symlinks", "--error-format", "json"],
                cwd=directory,
                env={"HOME": temp, "BUF_CACHE_DIR": str(directory / "cache"), "LANG": "C.UTF-8"},
                timeout=5,
                check=False,
                text=True,
                capture_output=True,
            )

        if report.returncode == 0:
            print('{"status":"compatible","violations":[]}')
            return 0
        if report.returncode == 100:
            findings = [json.loads(line) for line in report.stdout.splitlines() if line]
            if findings and all(isinstance(finding, dict) and finding.get("type") not in (None, "COMPILE")
                                for finding in findings):
                print(json.dumps({"status": "breaking", "violations": findings}))
                return 1
        parser.error("Buf could not compare the bounded standalone local contracts")
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
