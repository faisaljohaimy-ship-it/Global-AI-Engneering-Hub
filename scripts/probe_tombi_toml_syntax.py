"""Replay the version, duplicate-key and input-boundary checks for Tombi."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


TOOL = Path(__file__).resolve().parents[1] / "tools/tombi-toml-syntax/check.py"
MULTILINE = b'[service]\nbackend = {\n  name = "local",\n  port = 8080,\n}\n'
DUPLICATE = b"[service]\nport = 8080\nport = 8081\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tombi", type=Path)
    binary = parser.parse_args().tombi.resolve(strict=True)
    with TemporaryDirectory(prefix="f1-tombi-probe-") as folder:
        root = Path(folder)
        workspace = root / "inputs"
        workspace.mkdir()
        (workspace / "valid.toml").write_bytes(b"[service]\nport = 8080\n")
        (workspace / "multiline.toml").write_bytes(MULTILINE)
        (workspace / "duplicate.toml").write_bytes(DUPLICATE)
        (workspace / "directive.toml").write_bytes(b'\xef\xbb\xbf#:schema "https://example.invalid/schema.json"\nx = 1\n')
        (workspace / "oversize.toml").write_bytes(b" " * (128 * 1024 + 1))
        (root / "outside.toml").write_bytes(DUPLICATE)
        (workspace / "linked.toml").symlink_to(root / "outside.toml")
        (workspace / "tombi.toml").write_bytes(b"invalid-host-configuration-sentinel")
        wrong_binary = root / "wrong-binary"
        wrong_binary.write_bytes(b"synthetic wrong executable")

        def run(file, version, executable=binary):
            result = subprocess.run(
                [sys.executable, "-I", "-B", TOOL, "--workspace", workspace, "--tombi", executable,
                 "--toml-version", version, file],
                cwd=workspace, env={"HOME": folder, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                capture_output=True, check=False, text=True, timeout=20,
            )
            assert result.stderr == ""
            assert str(workspace) not in result.stdout
            assert "8081" not in result.stdout and "duplicate key: port" not in result.stdout
            return {"exit": result.returncode, **json.loads(result.stdout)}

        cases = {
            "valid-v1.0": run("valid.toml", "1.0"),
            "multiline-v1.1": run("multiline.toml", "1.1"),
            "multiline-v1.0": run("multiline.toml", "1.0"),
            "duplicate-v1.1": run("duplicate.toml", "1.1"),
            "input-directive": run("directive.toml", "1.1"),
            "oversize": run("oversize.toml", "1.0"),
            "outside": run("../outside.toml", "1.0"),
            "symlink": run("linked.toml", "1.0"),
            "wrong-binary": run("valid.toml", "1.0", wrong_binary),
        }
    for name in ("valid-v1.0", "multiline-v1.1"):
        assert cases[name]["exit"] == 0 and cases[name]["diagnostic_count"] == 0, cases
    assert cases["multiline-v1.0"]["exit"] == 1, cases
    assert {row["code"] for row in cases["multiline-v1.0"]["diagnostics"]} == {
        "syntax/inline-table-must-single-line", "syntax/forbidden-inline-table-last-comma",
    }, cases
    assert cases["duplicate-v1.1"]["exit"] == 1 and cases["duplicate-v1.1"]["diagnostics"] == [
        {"code": "syntax/duplicate-key", "line": 3, "column": 1},
    ], cases
    for name in ("input-directive", "oversize", "outside", "symlink", "wrong-binary"):
        assert cases[name]["exit"] == 2 and cases[name]["status"] == "refused", cases
    print(json.dumps({"status": "passed", "native_version": "1.11.4", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
