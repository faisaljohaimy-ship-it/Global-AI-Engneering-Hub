"""Replay synthetic line-budget acceptance cases with the pinned native runtime."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


CHECKER = Path(__file__).resolve().parents[1] / "tools/gnu-diff-budget/check.py"


def run(runtime):
    with tempfile.TemporaryDirectory(prefix="f1-diff-fixtures-") as directory:
        root = Path(directory) / "workspace"
        root.mkdir()
        old = "السطر الأول\nقبل\nثابت\n".encode()
        new = "السطر الأول\nبعد\nثابت\nإضافة\n".encode()
        (root / "old.txt").write_bytes(old)
        (root / "new.txt").write_bytes(new)
        (root / "binary.txt").write_bytes(b"\0binary")
        (root / "too-many.txt").write_bytes(b"line\n" * 2049)
        (root / "linked.txt").symlink_to("old.txt")
        (root / "indirect").symlink_to("..")
        (root / "unfinished.txt").write_bytes(b"test")
        (root / "finished.txt").write_bytes(b"test\n")
        candidates = (
            ("within_budget", 3, "old.txt", "new.txt", 0, (2, 1)),
            ("exceeds_budget", 2, "old.txt", "new.txt", 1, (2, 1)),
            ("identical", 0, "old.txt", "old.txt", 0, (0, 0)),
            ("newline_change", 2, "unfinished.txt", "finished.txt", 0, (1, 1)),
            ("binary_input", 2, "old.txt", "binary.txt", 2, None),
            ("line_cap", 2, "old.txt", "too-many.txt", 2, None),
            ("outside_workspace", 1, "../outside.txt", "new.txt", 2, None),
            ("final_symlink", 1, "old.txt", "linked.txt", 2, None),
            ("intermediate_symlink", 1, "old.txt", "indirect/outside.txt", 2, None),
        )
        results = {}
        for name, budget, before, after, exit_code, expected in candidates:
            child = subprocess.run(
                [sys.executable, "-I", "-B", str(CHECKER), "--workspace", str(root),
                 "--runtime", str(runtime), "--max-changed", str(budget), before, after],
                capture_output=True, check=False, text=True, timeout=8,
            )
            assert child.returncode == exit_code, (name, child.returncode, child.stderr)
            if expected is not None:
                report = json.loads(child.stdout)
                assert (report["added"], report["removed"]) == expected, (name, report)
                assert report["within_budget"] == (exit_code == 0)
                results[name] = {"exit": exit_code, **report}
            else:
                assert child.stdout == "", (name, child.stdout)
                results[name] = {"exit": exit_code, "refused": True}
        assert (root / "old.txt").read_bytes() == old and (root / "new.txt").read_bytes() == new
        return {"status": "passed", "cases": results, "input_unchanged": True,
                "executable_sha256": hashlib.sha256((runtime / "diff").read_bytes()).hexdigest()}


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1]).resolve(strict=True)), sort_keys=True))
