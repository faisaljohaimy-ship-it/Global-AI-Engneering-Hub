"""Validate one bounded candidate file with the vendored OpenAI Codex validator."""

import argparse
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile


MAX_BYTES = 64 * 1024


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--workspace", type=Path, default=Path.cwd(), help="Authorized input root")
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        directory = args.directory.resolve(strict=True)
        if not workspace.is_dir() or not directory.is_relative_to(workspace):
            parser.error("candidate directory is outside the authorized workspace")
        source = directory / "SKILL.md"
        with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                parser.error("expected a regular SKILL.md no larger than 64 KiB")
            data = file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            parser.error("SKILL.md grew beyond the 64 KiB limit")
        data.decode("utf-8")
    except (OSError, UnicodeError):
        parser.error("a readable UTF-8 SKILL.md is required")

    validator = Path(__file__).resolve().with_name("quick_validate.py")
    with tempfile.TemporaryDirectory(prefix="gaie-skill-check-") as folder:
        (Path(folder) / "SKILL.md").write_bytes(data)
        try:
            return subprocess.run([sys.executable, "-I", "-B", str(validator), folder],
                                  env={"HOME": folder, "LANG": "C.UTF-8"}, timeout=5).returncode
        except subprocess.TimeoutExpired:
            parser.error("skill validation timed out")


if __name__ == "__main__":
    raise SystemExit(main())
