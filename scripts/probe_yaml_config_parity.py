"""Verify allowed YAML configuration drift and forbidden service drift."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def verify(binary, tool, workspace, candidate, code, expected):
    source = workspace / "repeat.yaml"
    source.write_text(candidate, encoding="utf-8")
    base = workspace / "reference.yaml"
    original = (base.read_bytes(), source.read_bytes())
    run = subprocess.run(
        [sys.executable, "-B", str(tool), "--binary", str(binary), "--workspace", str(workspace),
         "--baseline", base.name, "--candidate", source.name, "--allow", "scaling"],
        capture_output=True, text=True, timeout=25, check=False,
    )
    result = json.loads(run.stdout)
    if run.returncode != code or result.get("unexpected_sections") != expected:
        raise RuntimeError(f"unexpected case: {run.stdout} {run.stderr}")
    if "scaling" not in result["changed_sections"] or original != (base.read_bytes(), source.read_bytes()):
        raise RuntimeError("missing authorized change or source was changed")
    return {"exit": run.returncode, **result}


def probe(binary, tool):
    shared = "  release: !!timestamp 2026-12-05\n  codes: {7: ready}\n  limit: 1\n"
    baseline = "service:\n  timeout_ms: 1000\n  telemetry: false\n" + shared + "scaling: {workers: 1}\n"
    candidate = "# Same service settings, repeat workload uses more workers\nscaling: {workers: 3}\n"
    candidate += "service:\n  telemetry: false\n" + shared + "  timeout_ms: 1000\n"
    with tempfile.TemporaryDirectory(prefix="f1-yaml-parity-") as folder:
        workspace = Path(folder)
        (workspace / "reference.yaml").write_text(baseline, encoding="utf-8")
        cases = {
            "allowed-scaling": verify(binary, tool, workspace, candidate, 0, []),
            "timeout-drift": verify(binary, tool, workspace, candidate.replace("1000", "2000"), 1, ["service"]),
            "typed-drift": verify(binary, tool, workspace, candidate.replace("false", "0"), 1, ["service"]),
            "timestamp-tag-drift": verify(
                binary, tool, workspace, candidate.replace("!!timestamp 2026-12-05", "'2026-12-05'"), 1, ["service"],
            ),
            "numeric-key-drift": verify(
                binary, tool, workspace, candidate.replace("{7: ready}", "{'7': ready}"), 1, ["service"],
            ),
            "float-tag-drift": verify(
                binary, tool, workspace, candidate.replace("limit: 1", "limit: 1.0"), 1, ["service"],
            ),
        }
    return {"status": "passed", "cases": cases, "files_unchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/yq-config-parity/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.binary.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
