"""Exercise a pinned, local Qwen GGUF tokenizer against synthetic inputs."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


TOOL = Path(__file__).resolve().parents[1] / "tools/qwen-gguf-token-budget/count.py"
FIXTURE = "حد السياق للمراجعة العربية. Audit alias preservation in the local project.\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("model", type=Path)
    options = parser.parse_args()
    with TemporaryDirectory(prefix="f1-qwen-token-fixtures-") as folder:
        root = Path(folder)
        workspace = root / "fixtures"
        workspace.mkdir()
        (workspace / "bilingual.txt").write_text(FIXTURE, encoding="utf-8")
        (root / "outside.txt").write_text(FIXTURE, encoding="utf-8")
        (workspace / "linked.txt").symlink_to(root / "outside.txt")
        (workspace / "oversized.txt").write_bytes(b"x" * 8193)
        (root / "unreviewed.tar.gz").write_bytes(b"synthetic wrong archive")
        (root / "unreviewed.gguf").write_bytes(b"synthetic wrong artifact")

        def run(name, maximum, runtime=options.runtime, model=options.model):
            command = [
                sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace),
                "--runtime", str(runtime), "--model", str(model),
                "--max-tokens", str(maximum), name,
            ]
            result = subprocess.run(
                command, capture_output=True, text=True, check=False, timeout=40,
                env={"PATH": "/usr/bin:/bin", "HOME": folder, "LANG": "C.UTF-8"},
            )
            assert result.stderr == ""
            assert FIXTURE.strip() not in result.stdout
            data = json.loads(result.stdout)
            return {"exit": result.returncode, "status": data["status"], "raw_tokens": data.get("raw_tokens")}

        cases = {
            "exact-boundary": run("bilingual.txt", 17),
            "over-budget": run("bilingual.txt", 16),
            "outside-workspace": run("../outside.txt", 17),
            "symlink": run("linked.txt", 17),
            "oversized": run("oversized.txt", 17),
            "wrong-runtime": run("bilingual.txt", 17, runtime=root / "unreviewed.tar.gz"),
            "wrong-model": run("bilingual.txt", 17, model=root / "unreviewed.gguf"),
        }
    assert cases["exact-boundary"] == {"exit": 0, "status": "passed", "raw_tokens": 17}, cases
    assert cases["over-budget"] == {"exit": 1, "status": "over-budget", "raw_tokens": 17}, cases
    for name, result in cases.items():
        if name not in {"exact-boundary", "over-budget"}:
            assert result == {"exit": 2, "status": "unavailable", "raw_tokens": None}, cases
    print(json.dumps({"status": "passed", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
