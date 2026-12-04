"""Generate an offline CycloneDX npm inventory and require explicit package URLs."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess


VERSION = "7.0.1"
LOCK_SHA256 = "d8e813a1ab7a17e4bd1df06eb592cb5546acc59d8a8d2300208c5cf2d58871cd"
MAX_SOURCE = 4 * 1024 * 1024


def scan(tool_root, npm_cli, workspace):
    lockfile = tool_root / "package-lock.json"
    if hashlib.sha256(lockfile.read_bytes()).hexdigest() != LOCK_SHA256:
        raise ValueError("tool lock does not match the reviewed CycloneDX installation")
    manifest = tool_root / "node_modules/@cyclonedx/cyclonedx-npm/package.json"
    if json.loads(manifest.read_bytes()).get("version") != VERSION:
        raise ValueError(f"expected CycloneDX npm {VERSION}")

    inputs = []
    for name in ("package.json", "package-lock.json"):
        path = (workspace / name).resolve(strict=True)
        if not path.is_relative_to(workspace) or not path.is_file() or path.stat().st_size > MAX_SOURCE:
            raise ValueError(f"{name} must be a regular file no larger than 4 MiB in the workspace")
        inputs.extend(("--ro-bind", str(path), f"/input/{name}"))

    node = shutil.which("node")
    if not node:
        raise ValueError("a reviewed Node.js executable is required")
    if npm_cli.name != "npm-cli.js" or npm_cli.parent.name != "bin" or not npm_cli.is_file():
        raise ValueError("supply the reviewed npm installation's bin/npm-cli.js")
    sandbox = [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--ro-bind", str(Path(node).resolve(strict=True)), "/node",
        "--ro-bind", str(npm_cli.parent.parent), "/npm",
        "--ro-bind", str(tool_root), "/tool",
        *inputs, "--chdir", "/input",
        "--setenv", "npm_execpath", "/npm/bin/npm-cli.js",
        "--setenv", "HOME", "/tmp", "--setenv", "npm_config_cache", "/tmp/npm-cache",
        "--setenv", "npm_config_offline", "true", "--setenv", "npm_config_ignore_scripts", "true",
        "--setenv", "npm_config_userconfig", "/tmp/npm-user-config", "--setenv", "npm_config_globalconfig", "/tmp/npm-global-config",
        "/node", "/tool/node_modules/@cyclonedx/cyclonedx-npm/bin/cyclonedx-npm-cli.js",
        "--package-lock-only", "--flatten-components", "--output-format", "JSON", "--spec-version", "1.7", "--output-reproducible",
        "/input/package.json",
    ]
    result = subprocess.run(sandbox, stdin=subprocess.DEVNULL, capture_output=True, timeout=25, check=False)
    if result.returncode:
        raise ValueError(f"isolated CycloneDX generator failed (exit {result.returncode})")
    report = json.loads(result.stdout)
    if not isinstance(report, dict) or report.get("bomFormat") != "CycloneDX" or report.get("specVersion") != "1.7":
        raise ValueError("expected a CycloneDX 1.7 JSON inventory")
    components = report.get("components", [])
    if not isinstance(components, list) or any(not isinstance(item, dict) for item in components):
        raise ValueError("expected a list of CycloneDX components")
    return sorted({purl for item in components if isinstance(purl := item.get("purl"), str)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool-root", required=True, type=Path)
    parser.add_argument("--npm-cli", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--require-component", required=True, action="append", help="expected npm Package URL")
    args = parser.parse_args()
    if any(not purl.startswith("pkg:npm/") or len(purl) > 512 for purl in args.require_component):
        parser.error("use exact npm Package URLs of up to 512 characters")
    try:
        components = scan(args.tool_root.resolve(strict=True), args.npm_cli.resolve(strict=True),
                          args.workspace.resolve(strict=True))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    missing = sorted(set(args.require_component) - set(components))
    print(json.dumps({"status": "missing" if missing else "passed", "spec": "CycloneDX 1.7",
                      "version": VERSION, "count": len(components), "missing": missing}))
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
