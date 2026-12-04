"""Verify the Miller CSV and Git object budgets with local synthetic fixtures."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def check(tool, *args):
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(ROOT / "tools" / tool / "check.py"), *map(str, args)],
        capture_output=True, text=True, timeout=30, check=False,
    )
    return {"exit": result.returncode, "result": json.loads(result.stdout) if result.stdout else None}


def probe_miller(root, binary):
    (root / "complete.csv").write_text('id,summary\n1,"two\nlines"\n2,one\n', encoding="utf-8")
    (root / "ragged.csv").write_text("id,value\n1,x,unexpected\n", encoding="utf-8")
    (root / "linked.csv").symlink_to(root / "complete.csv")
    args = ("--workspace", root, "--miller", binary)
    cases = {
        "within_budget": check("miller-csv-row-budget", *args, "--max-rows", 2, "complete.csv"),
        "over_budget": check("miller-csv-row-budget", *args, "--max-rows", 1, "complete.csv"),
        "ragged": check("miller-csv-row-budget", *args, "--max-rows", 2, "ragged.csv"),
        "linked": check("miller-csv-row-budget", *args, "--max-rows", 2, "linked.csv"),
    }
    if cases != {
        "within_budget": {"exit": 0, "result": {"rows": 2, "max_rows": 2, "within_budget": True}},
        "over_budget": {"exit": 1, "result": {"rows": 2, "max_rows": 1, "within_budget": False}},
        "ragged": {"exit": 2, "result": None},
        "linked": {"exit": 2, "result": None},
    }:
        raise RuntimeError(f"Unexpected Miller result: {cases}")
    return {"status": "passed", "cases": cases}


def probe_git_sizer(root, binary):
    checkout = root / "synthetic"
    checkout.mkdir()

    def git(*args):
        subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-C", str(checkout), *args],
            capture_output=True, check=True, timeout=10,
            env={"PATH": "/usr/bin:/bin", "HOME": str(root), "GIT_CONFIG_NOSYSTEM": "1"},
        )

    git("init", "--quiet", "--template=")
    (checkout / "a.txt").write_bytes(b"alpha")
    (checkout / "b.txt").write_bytes(b"bravo-charlie")
    git("add", "--", "a.txt", "b.txt")
    git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "--quiet", "-m", "Fixture")
    args = ("--git-sizer", binary, "--repository", checkout)
    cases = {
        "within_budget": check("git-sizer-object-budget", *args, "--max-blob-bytes", 13),
        "over_budget": check("git-sizer-object-budget", *args, "--max-blob-bytes", 12),
        "missing_metadata": check("git-sizer-object-budget", "--git-sizer", binary, "--repository", root, "--max-blob-bytes", 13),
    }
    if cases != {
        "within_budget": {"exit": 0, "result": {"largest_blob_bytes": 13, "max_blob_bytes": 13, "within_budget": True}},
        "over_budget": {"exit": 1, "result": {"largest_blob_bytes": 13, "max_blob_bytes": 12, "within_budget": False}},
        "missing_metadata": {"exit": 2, "result": None},
    }:
        raise RuntimeError(f"Unexpected git-sizer result: {cases}")
    return {"status": "passed", "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--miller", required=True, type=Path)
    parser.add_argument("--git-sizer", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-data-budgets-") as folder:
        root = Path(folder)
        results = {"miller_csv": probe_miller(root, args.miller), "git_sizer": probe_git_sizer(root, args.git_sizer)}
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
