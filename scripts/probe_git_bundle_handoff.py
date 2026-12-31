"""Prove local Git bundle handoff verification with complete and missing history."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile


def seed(runtime, tool, folder):
    api = runpy.run_path(str(tool), run_name="f1_git_fixture")
    approved = folder / "runtime"
    api["stage_runtime"](runtime, approved)
    data = folder / "data"
    data.mkdir()
    command = [
        *api["sandbox_runtime"](approved), "--bind", str(data), "/fixture", "--chdir", "/fixture",
        "--setenv", "GIT_AUTHOR_NAME", "F1 Fixture", "--setenv", "GIT_COMMITTER_NAME", "F1 Fixture",
        "--setenv", "GIT_AUTHOR_EMAIL", "fixture@example.invalid", "--setenv", "GIT_COMMITTER_EMAIL", "fixture@example.invalid",
        "--setenv", "GIT_AUTHOR_DATE", "2026-01-01T00:00:00Z", "--setenv", "GIT_COMMITTER_DATE", "2026-01-01T00:00:00Z",
        "/tool/git", "--no-pager", "-c", "core.hooksPath=/dev/null", "-c", "protocol.allow=never",
    ]

    def git(*args, contents=""):
        result = subprocess.run([*command, *args], input=contents, text=True,
                                capture_output=True, timeout=15, check=False)
        if result.returncode:
            raise RuntimeError(f"fixture Git operation failed: {args} {result.stderr}")
        return result.stdout.strip()

    git("init", "--bare", "--initial-branch=main", "--object-format=sha1", "--template=", "source.git")
    git("init", "--bare", "--initial-branch=main", "--object-format=sha1", "--template=", "empty.git")
    object_id = git("--git-dir=source.git", "hash-object", "-w", "--stdin", contents="fixture content\n")
    tree = git("--git-dir=source.git", "mktree", contents=f"100644 blob {object_id}\tfixture.txt\n")
    first = git("--git-dir=source.git", "commit-tree", tree, "-m", "base fixture")
    git("--git-dir=source.git", "update-ref", "refs/heads/main", first)
    shutil.copytree(data / "source.git", data / "receiver.git")
    second = git("--git-dir=source.git", "commit-tree", tree, "-p", first, "-m", "incremental handoff")
    git("--git-dir=source.git", "update-ref", "refs/heads/main", second)
    git("--git-dir=source.git", "bundle", "create", "--version=2",
        "handoff.bundle", f"{first}..refs/heads/main")
    shutil.copytree(data / "receiver.git", data / "disconnected.git")
    (data / "disconnected.git" / "refs" / "heads" / "main").unlink()
    git("--git-dir=disconnected.git", "bundle", "verify", "handoff.bundle")
    detached = data / "detached.git"
    shutil.copytree(data / "source.git", detached)
    (detached / "HEAD").write_text(f"{second}\n", encoding="ascii")
    (detached / "refs" / "heads" / "main").unlink()
    return data


def verdict(runtime, tool, workspace, receiver, expected_code, expected_status):
    run = subprocess.run(
        [sys.executable, "-B", str(tool), "--runtime", str(runtime), "--workspace", str(workspace),
         "--bundle", "handoff.bundle", "--receiver", receiver],
        capture_output=True, text=True, timeout=37, check=False,
    )
    result = json.loads(run.stdout)
    if (run.returncode, result["status"]) != (expected_code, expected_status):
        raise RuntimeError(f"unexpected bundle verdict: {run.stdout} {run.stderr}")
    return {"exit": run.returncode, **result}


def probe(runtime, tool):
    with tempfile.TemporaryDirectory(prefix="f1-git-bundle-probe-") as scratch:
        workspace = seed(runtime, tool, Path(scratch))
        receiver = workspace / "receiver.git"
        sentinel = "[include]\n    path = /forbidden/repo-config\n"
        (receiver / "config").write_text(sentinel, encoding="utf-8")
        original = sha256((workspace / "handoff.bundle").read_bytes()).hexdigest()
        original_repo = {path.relative_to(receiver): sha256(path.read_bytes()).hexdigest()
                         for path in receiver.rglob("*") if path.is_file()}
        cases = {
            "receiver-with-prerequisite": verdict(runtime, tool, workspace, "receiver.git", 0, "passed"),
            "detached-head-descendant": verdict(runtime, tool, workspace, "detached.git", 0, "passed"),
            "receiver-missing-prerequisite": verdict(runtime, tool, workspace, "empty.git", 1, "missing-prerequisites"),
            "receiver-disconnected-prerequisite": verdict(
                runtime, tool, workspace, "disconnected.git", 1, "unreachable-prerequisites",
            ),
        }
        if any(case["prerequisites"] != 1 for case in cases.values()):
            raise RuntimeError("fixture must contain one incremental prerequisite")
        if original != sha256((workspace / "handoff.bundle").read_bytes()).hexdigest():
            raise RuntimeError("verification modified the bundle")
        current_repo = {path.relative_to(receiver): sha256(path.read_bytes()).hexdigest()
                        for path in receiver.rglob("*") if path.is_file()}
        if current_repo != original_repo:
            raise RuntimeError("verification changed the receiver")
        alternates = receiver / "objects" / "info" / "alternates"
        alternates.write_text("/forbidden/alternate-objects\n", encoding="utf-8")
        cases["alternate-store-refused"] = verdict(runtime, tool, workspace, "receiver.git", 2, "unavailable")
        if "alternates" not in cases["alternate-store-refused"].get("reason", ""):
            raise RuntimeError("receiver alternates were not explicitly refused")
    return {
        "status": "passed",
        "cases": cases,
        "native_verify_passed_disconnected_fixture": True,
        "bundle_and_receiver_unchanged": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/git-bundle-handoff/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.runtime.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
