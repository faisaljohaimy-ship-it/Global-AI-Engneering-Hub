"""Verify metadata-only OSV matches and nonmatches on two synthetic ecosystems."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/osv-offline-advisory-snapshot/check.py"


def inventory(pypi, npm):
    return {"packages": [{"ecosystem": "PyPI", "name": "idna", "version": pypi},
                         {"ecosystem": "npm", "name": "semver", "version": npm}]}


def run(workspace, scanner, database, name="inventory.json"):
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), "--scanner", str(scanner),
         "--advisories", str(database), name], capture_output=True, text=True, check=False, timeout=20,
    )
    return result.returncode, json.loads(result.stdout) if result.stdout else result.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scanner", type=Path)
    parser.add_argument("advisories", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-osv-probe-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        source = workspace / "inventory.json"
        source.write_text(json.dumps(inventory("3.7", "7.8.6")), encoding="utf-8")
        clean, report = run(workspace, args.scanner, args.advisories)
        if clean != 0 or report["matched_advisories"] or report["checked_coordinates"] != 2:
            raise SystemExit(f"The pinned advisory nonmatches were not reported: {report}")
        source.write_text(json.dumps(inventory("3.6", "7.8.6")), encoding="utf-8")
        hit, known = run(workspace, args.scanner, args.advisories)
        if hit != 1 or known["matched_advisories"] != [
            {"ecosystem": "PyPI", "name": "idna", "version": "3.6", "advisories": ["GHSA-jjg7-2v4v-x38h"]}
        ]:
            raise SystemExit(f"The expected public PyPI advisory was not reported: {known}")
        source.write_text(json.dumps(inventory("3.7", "7.5.1")), encoding="utf-8")
        npm_hit, npm = run(workspace, args.scanner, args.advisories)
        if npm_hit != 1 or npm["matched_advisories"] != [
            {"ecosystem": "npm", "name": "semver", "version": "7.5.1", "advisories": ["GHSA-c2qf-rxjj-qqgw"]}
        ]:
            raise SystemExit(f"The expected public npm advisory was not reported: {npm}")
        invalid_npm_versions = {}
        for version in ("07.5.1", "7.05.1", "7.5.01"):
            source.write_text(json.dumps(inventory("3.7", version)), encoding="utf-8")
            code, reason = run(workspace, args.scanner, args.advisories)
            if code != 2 or "version scope" not in reason:
                raise SystemExit(f"Invalid npm SemVer {version} was accepted: {reason}")
            invalid_npm_versions[version] = code
        outside, reason = run(workspace, args.scanner, args.advisories, "../outside.json")
        if outside != 2 or "approved workspace" not in reason:
            raise SystemExit(f"An out-of-scope inventory was accepted: {reason}")
        print(json.dumps({"status": "passed", "no_match": {"exit": clean, **report},
                          "pypi_advisory": {"exit": hit, **known}, "npm_advisory": {"exit": npm_hit, **npm},
                          "outside_workspace": outside, "invalid_npm_versions": invalid_npm_versions, "dependency_code_runs": 0}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
