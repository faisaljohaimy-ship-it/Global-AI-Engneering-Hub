"""Verify that publint detects an export omitted by npm's offline pack list."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


def verify_case(cli, workspace, omit_export, expected_exit):
    manifest = {
        "name": "f1-synthetic-exports-fixture",
        "version": "1.0.0",
        "type": "module",
        "exports": "./dist/index.js",
        "files": ["placeholder.js" if omit_export else "dist"],
        "scripts": {"prepack": "node -e \"process.exit(42)\""},
    }
    (workspace / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    run = subprocess.run(
        ["bwrap", "--unshare-net", "--die-with-parent", "--ro-bind", "/", "/",
         "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
         "--ro-bind", str(workspace), "/tmp/workspace", "--chdir", "/tmp/workspace",
         "--clearenv", "--setenv", "PATH", os.environ["PATH"], "--setenv", "HOME", "/tmp",
         "--setenv", "npm_config_userconfig", "/dev/null", "--setenv", "npm_config_offline", "true",
         "--setenv", "npm_config_ignore_scripts", "true",
         "node", str(cli), "--strict", "--pack", "npm", "/tmp/workspace"],
        capture_output=True, text=True, timeout=25, check=False,
    )
    expected_text = "is not published" if omit_export else "All good!"
    if run.returncode != expected_exit or expected_text not in run.stdout:
        raise RuntimeError(f"expected exit {expected_exit} and {expected_text!r}: {run.stdout} {run.stderr}")
    return {"exit": run.returncode, "output": run.stdout.strip().splitlines()}


def probe(cli):
    package = json.loads((cli.parent.parent / "package.json").read_text(encoding="utf-8"))
    if (package["name"], package["version"]) != ("publint", "0.3.25"):
        raise ValueError("probe requires the reviewed publint@0.3.25 runtime")
    with tempfile.TemporaryDirectory(prefix="f1-package-exports-") as folder:
        workspace = Path(folder)
        (workspace / "dist").mkdir()
        (workspace / "dist/index.js").write_text("export const ready = true;\n", encoding="utf-8")
        (workspace / "placeholder.js").write_text("export const placeholder = true;\n", encoding="utf-8")
        cases = {
            "publishable-export": verify_case(cli, workspace, False, 0),
            "excluded-export": verify_case(cli, workspace, True, 1),
        }
        if list(workspace.glob("*.tgz")):
            raise RuntimeError("dry-run unexpectedly produced a package archive")
    return {"status": "passed", "version": package["version"], "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cli", type=Path, help="absolute or relative path to reviewed publint/src/cli.js")
    args = parser.parse_args()
    print(json.dumps(probe(args.cli.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
