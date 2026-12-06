"""Replay the reviewed Buildifier format check with isolated synthetic BUILD input."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "tools/buildifier-format-check/check.py"
REVISION = "82285db8e1af42013d863701e44735b1e07bdefe"
BINARY_SHA256 = "470844069d710d0b7740e55007071c63e4d00be89a833dce5d1a91790e84dc28"
CANONICAL = b'''load(":missing.bzl", "fixture_rule")

fixture_rule(
    name = "fixture",
    srcs = ["source.cc"],
)
'''
DRIFTED = CANONICAL.replace(b'    name = "fixture",', b'  name= "fixture",')
INERT = b'''load(":fixture_does_not_exist.bzl", "fixture_rule")

fail("synthetic fixture must never execute")
'''


def execute(binary, workspace, filename, *expected, config=None):
    environment = {"PATH": "/usr/bin:/bin", "HOME": str(workspace), "BUILDIFIER_CONFIG": str(config or "")}
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-B", str(ADAPTER), "--buildifier", str(binary),
         "--workspace", str(workspace), "--build-file", filename],
        capture_output=True, check=False, timeout=10, env=environment,
    )
    report = json.loads(result.stdout)
    assert not result.stderr, result.stderr
    assert (result.returncode, report["status"]) == expected, (filename, result.returncode, report)
    return {"exit": result.returncode, **report}


def native_version(binary):
    result = subprocess.run(
        ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
         "--ro-bind", str(binary), "/tool/buildifier", "--remount-ro", "/", "--chdir", "/", "--",
         "/tool/buildifier", "--version"],
        capture_output=True, check=True, timeout=8, env={"PATH": "/usr/bin:/bin"},
    )
    lines = [line.strip() for line in result.stdout.decode("ascii").splitlines()]
    assert not result.stderr
    assert lines == ["buildifier version: 10.2.0", f"buildifier scm revision: {REVISION}"], lines
    return {"version": "10.2.0", "source_revision": REVISION}


def probe(binary, root):
    workspace = root / "authorized"
    workspace.mkdir()
    filename = workspace / "BUILD"
    outside = root / "BUILD"
    outside.write_bytes(CANONICAL)
    cases = {}

    def case(name, data, exit_code, status, *, entry="BUILD", config=None):
        path = workspace / entry
        path.write_bytes(data)
        cases[name] = execute(binary, workspace, entry, exit_code, status, config=config)
        assert path.read_bytes() == data, name
        return cases[name]

    matched = case("canonical", CANONICAL, 0, "matched")
    assert matched["canonical_sha256"] == sha256(CANONICAL).hexdigest()
    drift = case("format_drift", DRIFTED, 1, "drift")
    assert drift["canonical_sha256"] == matched["canonical_sha256"]
    assert drift["first_difference_line"] == 4
    assert case("same_drift_again", DRIFTED, 1, "drift") == drift
    assert case("build_dot_bazel", CANONICAL, 0, "matched", entry="BUILD.bazel") == matched
    assert case("source_is_parsed_not_evaluated", INERT, 0, "matched")["canonical_sha256"] == sha256(INERT).hexdigest()
    syntax = case("bad_syntax", b'fixture_rule(\n', 2, "refused")
    assert syntax["reason"] == "Buildifier rejected BUILD syntax" and syntax["line"] > 0
    config = workspace / ".buildifier.json"
    config.write_bytes(b"{invalid config that must never be loaded\n")
    (workspace / "WORKSPACE").write_bytes(b"# synthetic config discovery marker\n")
    assert case("repository_and_environment_config_ignored", DRIFTED, 1, "drift", config=config) == drift
    case("control_comment_refused", b"# buildifier: leave-alone\n" + DRIFTED, 2, "refused")
    case("invalid_utf8", b"\xe2", 2, "refused")
    case("nul_refused", b"# \x00\n", 2, "refused")
    case("oversize_refused", b"#" * (16 * 1024 + 1), 2, "refused")
    case("empty_refused", b"", 2, "refused")
    cases["parent_path_refused"] = execute(binary, workspace, "../BUILD", 2, "refused")
    cases["absolute_path_refused"] = execute(binary, workspace, str(outside), 2, "refused")
    linked_root = root / "linked-workspace"
    linked_root.symlink_to(workspace, target_is_directory=True)
    cases["symlink_workspace_refused"] = execute(binary, linked_root, "BUILD", 2, "refused")
    filename.unlink()
    filename.symlink_to(outside)
    cases["symlink_fixture_refused"] = execute(binary, workspace, "BUILD", 2, "refused")
    filename.unlink()
    filename.hardlink_to(outside)
    cases["hardlink_fixture_refused"] = execute(binary, workspace, "BUILD", 2, "refused")
    filename.unlink()
    os.mkfifo(filename)
    cases["fifo_fixture_refused"] = execute(binary, workspace, "BUILD", 2, "refused")
    filename.unlink()
    assert outside.read_bytes() == CANONICAL

    filename.write_bytes(CANONICAL)
    changed = root / "same-size-wrong-bin"
    pinned = binary.read_bytes()
    changed.write_bytes(bytes([pinned[0] ^ 1]) + pinned[1:])
    assert sha256(pinned).hexdigest() == BINARY_SHA256
    rejected = execute(changed, workspace, "BUILD", 2, "refused")
    assert rejected["reason"] == "digest does not match the reviewed Buildifier release"
    cases["tampered_binary_refused"] = rejected
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("buildifier", type=Path)
    binary = parser.parse_args().buildifier.resolve(strict=True)
    assert sha256(binary.read_bytes()).hexdigest() == BINARY_SHA256
    with TemporaryDirectory() as temp:
        cases = probe(binary, Path(temp))
    print(json.dumps({
        "status": "passed", "binary_sha256": BINARY_SHA256, "native_version": native_version(binary),
        "inputs_unchanged": True, "cases": cases,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
