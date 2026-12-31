"""Exercise pnpm's offline lockfile-only graph on a synthetic workspace link."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/pnpm-workspace-lock-contract/check.py"
LOCK = """lockfileVersion: '9.0'
settings:
  autoInstallPeers: true
  excludeLinksFromLockfile: false
importers:
  .: {}
  packages/fixture-app:
    dependencies:
      fixture-helper:
        specifier: workspace:*
        version: link:../fixture-helper
  packages/fixture-helper: {}
  packages/fixture-spare: {}
"""
CONTRACT = {"packages": {"fixture-app": {"version": "1.0.0", "links": ["fixture-helper"]},
                         "fixture-helper": {"version": "2.0.0", "links": []},
                         "fixture-spare": {"version": "3.0.0", "links": []}}}


def run(workspace, binary, filename="pnpm-lock.yaml"):
    process = subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), "--pnpm", str(binary),
         "--contract", "contract.json", filename], capture_output=True, text=True, check=False, timeout=20,
    )
    return process.returncode, json.loads(process.stdout) if process.stdout else process.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pnpm", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-pnpm-fixture-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        lock = workspace / "pnpm-lock.yaml"
        lock.write_text(LOCK, encoding="utf-8")
        (workspace / "contract.json").write_text(json.dumps(CONTRACT), encoding="utf-8")
        (workspace / ".npmrc").write_text("registry=https://example.invalid/fixture\n", encoding="utf-8")
        good, valid = run(workspace, args.pnpm)
        if good != 0 or valid["expected_links"] != 1 or valid["package_count"] != 3:
            raise SystemExit(f"The pinned local workspace link was not reported: {valid}")
        lock.write_text(LOCK.replace("version: link:../fixture-helper", "version: link:../fixture-spare"), encoding="utf-8")
        changed, mismatch = run(workspace, args.pnpm)
        if changed != 1 or mismatch["mismatched_importers"] != ["fixture-app"]:
            raise SystemExit(f"A redirected valid workspace link was not reported: {mismatch}")
        refused, reason = run(workspace, args.pnpm, "../outside.yaml")
        if refused != 2 or "approved workspace" not in reason or (workspace / "node_modules").exists():
            raise SystemExit(f"The workspace scope was not enforced: {reason}")
        print(json.dumps({"status": "passed", "valid": {"exit": good, **valid},
                          "redirected_link": {"exit": changed, **mismatch}, "outside_workspace": refused,
                          "node_modules_created": False, "host_config_used": False}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
