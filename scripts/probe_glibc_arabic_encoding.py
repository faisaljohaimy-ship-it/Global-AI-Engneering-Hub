"""Exercise the exact local GNU iconv adapter with synthetic Arabic text."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    args = parser.parse_args()
    checker = Path(__file__).resolve().parents[1] / "tools/glibc-arabic-encoding/check.py"
    arabic = "مرحبًا بالعربية، هذا نص تجريبي.\r\nرقم 1256\n"
    expected = hashlib.sha256(arabic.encode("utf-8")).hexdigest()
    cases = {}
    with tempfile.TemporaryDirectory(prefix="f1-iconv-") as private:
        workspace = Path(private) / "scope"
        workspace.mkdir()
        source = workspace / "arabic.txt"
        original = arabic.encode("cp1256")
        source.write_bytes(original)
        (workspace / "changed.txt").write_bytes(original.replace(b"1256", b"1257"))
        (workspace / "control.txt").write_bytes(original + b"\0")
        (workspace / "large.txt").write_bytes(b"x" * 32769)
        (workspace / "link.txt").symlink_to(source)
        (workspace / "subdir").symlink_to(workspace, target_is_directory=True)
        damaged = Path(private) / "bad-runtime"
        damaged.mkdir()
        (damaged / "iconv").write_bytes(b"not a verified runtime")
        fixtures = {
            "arabic-exact": ("arabic.txt", args.runtime, 0, "passed"),
            "digest-drift": ("changed.txt", args.runtime, 1, "mismatch"),
            "control-byte": ("control.txt", args.runtime, 1, "invalid-text"),
            "link": ("link.txt", args.runtime, 2, "refused"),
            "directory-link": ("subdir/arabic.txt", args.runtime, 2, "refused"),
            "outside-scope": ("../outside.txt", args.runtime, 2, "refused"),
            "oversized": ("large.txt", args.runtime, 2, "refused"),
            "unverified-runtime": ("arabic.txt", damaged, 2, "refused"),
        }
        for name, (relative, runtime, code, status) in fixtures.items():
            command = [sys.executable, "-I", "-B", str(checker), "--workspace", str(workspace),
                       "--runtime", str(runtime), "--expected-utf8-sha256", expected, relative]
            result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=15)
            output = json.loads(result.stdout)
            if (result.returncode, output["status"]) != (code, status):
                raise RuntimeError(f"{name} returned {result.returncode}: {output}")
            cases[name] = {"exit": result.returncode, **output}
        if source.read_bytes() != original or cases["arabic-exact"]["utf8_sha256"] != expected:
            raise RuntimeError("source bytes or the independently encoded UTF-8 digest did not match")
    print(json.dumps({"status": "passed", "cases": cases, "source_unchanged": True}, sort_keys=True))


if __name__ == "__main__":
    main()
