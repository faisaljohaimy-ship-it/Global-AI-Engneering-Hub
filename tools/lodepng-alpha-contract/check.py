"""Check dimensions and actual visible/transparent pixel counts of one small RGBA PNG."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory


REVISION = "079d5f920f602d306fef17e3edeb5810d82c9e55"
BINARY_SHA256 = "0c42d758ba63aa41e0e8cecb1d7c0451e0222bf9cd681c4485d5a571781310ec"
MAX_INPUT = 256 * 1024


def read_png(workspace, relative):
    path = (workspace / relative).resolve(strict=True)
    if relative.is_absolute() or not path.is_relative_to(workspace) or path.suffix != ".png":
        raise ValueError("expected one relative .png file inside the authorized workspace")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("expected a regular PNG without hard links")
        data = stream.read(MAX_INPUT + 1)
    if len(data) > MAX_INPUT:
        raise ValueError("PNG exceeds the 256 KiB input limit")
    return data


def observe(binary, data):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(binary, flags), "rb") as artifact:
        info = os.fstat(artifact.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("expected an independently stored regular decoder build")
        image = artifact.read(1024 * 1024 + 1)
    if len(image) > 1024 * 1024 or hashlib.sha256(image).hexdigest() != BINARY_SHA256:
        raise ValueError("binary does not match the reviewed Linux x86-64 LodePNG build")
    with TemporaryDirectory(prefix="f1-png-decoder-") as directory:
        decoder = Path(directory) / "decoder"
        decoder.write_bytes(image)
        decoder.chmod(0o500)
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
            "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--ro-bind", str(decoder), "/decoder", "--chdir", "/tmp", "/decoder",
        ]
        completed = subprocess.run(command, input=data, capture_output=True, timeout=10, check=False)
    if completed.returncode not in (0, 2):
        raise ValueError("isolated PNG decoder failed to run")
    return completed.returncode, json.loads(completed.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--width", required=True, type=int)
    parser.add_argument("--height", required=True, type=int)
    args = parser.parse_args()
    try:
        if not 1 <= args.width <= 1024 or not 1 <= args.height <= 1024:
            raise ValueError("expected dimensions must be between 1 and 1024")
        data = read_png(args.workspace.resolve(strict=True), args.image)
        code, report = observe(args.binary.resolve(strict=True), data)
        if code == 0:
            failed = []
            if (report["width"], report["height"]) != (args.width, args.height):
                failed.append("dimensions")
            if report["fully_transparent_pixels"] == 0 or report["visible_pixels"] == 0:
                failed.append("visible-artwork-and-transparent-background")
            report.update(status="failed" if failed else "passed", mismatches=failed)
            code = 1 if failed else 0
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps({"revision": REVISION, **report}))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
