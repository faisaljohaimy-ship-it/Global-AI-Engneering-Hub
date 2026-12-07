"""Reproduce offline Kubernetes v1 ConfigMap validation on synthetic manifests."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ADAPTER = Path(__file__).resolve().parents[1] / "tools/kubeconform-configmap/check.py"
CONFIGMAP = """apiVersion: v1
kind: ConfigMap
metadata:
  name: synthetic-headless-config
data:
  message: SYNTHETIC_GREEN
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kubeconform", type=Path)
    binary = parser.parse_args().kubeconform.resolve(strict=True)
    with TemporaryDirectory(prefix="f1-configmap-proof-") as folder:
        root = Path(folder)
        workspace = root / "selected"
        workspace.mkdir()
        fixtures = {
            "valid.yml": CONFIGMAP,
            "valid.json": json.dumps({
                "apiVersion": "v1", "kind": "ConfigMap",
                "metadata": {"name": "synthetic-headless-config"},
                "data": {"message": "SYNTHETIC_GREEN"},
            }),
            "numeric-data.yml": CONFIGMAP.replace("SYNTHETIC_GREEN", "42"),
            "unknown-property.yml": CONFIGMAP + "syntheticUnknown: true\n",
            "duplicate-key.yml": CONFIGMAP + "  message: synthetic-duplicate\n",
            "wrong-version.yml": CONFIGMAP.replace("apiVersion: v1", "apiVersion: v2"),
            "wrong-kind.yml": CONFIGMAP.replace("kind: ConfigMap", "kind: Secret"),
            "multiple.yml": CONFIGMAP + "---\n" + CONFIGMAP,
            "malformed-second.yml": CONFIGMAP + "---\nbroken: [\n",
            "after-end.yml": CONFIGMAP + "...\nbroken: [\n",
            "late-directive.yml": CONFIGMAP + "%YAML 1.1\n",
            "leading-bom-marker.yml": "\ufeff--- # start\n" + CONFIGMAP + "... # end\n# trailing comment\n",
            "scalar-markers.yml": CONFIGMAP.replace("message: SYNTHETIC_GREEN", "message: |\n    ---\n    ..."),
            "oversized.yml": " " * (128 * 1024 + 1),
        }
        for name, content in fixtures.items():
            (workspace / name).write_text(content, encoding="utf-8")
        outside = root / "outside.yml"
        outside.write_text(CONFIGMAP, encoding="utf-8")
        (workspace / "linked.yml").symlink_to(outside)
        wrong = root / "wrong-executable"
        wrong.write_bytes(b"synthetic unreviewed executable")

        altered = root / "altered-runtime"
        altered.mkdir()
        altered_adapter = altered / "check.py"
        altered_adapter.write_bytes(ADAPTER.read_bytes())
        (altered / "configmap-v1.json").write_text("{}", encoding="utf-8")

        def run(file, executable=binary, adapter=ADAPTER):
            result = subprocess.run(
                [sys.executable, "-I", "-B", adapter, "--workspace", workspace,
                 "--kubeconform", executable, file],
                cwd=workspace, env={"HOME": folder, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                capture_output=True, text=True, check=False, timeout=20,
            )
            assert not result.stderr
            for omitted in ("synthetic-headless-config", "SYNTHETIC_GREEN", "message", "syntheticUnknown", folder):
                assert omitted not in result.stdout
            return {"exit": result.returncode, **json.loads(result.stdout)}

        cases = {
            "valid": run("valid.yml"),
            "valid-json": run("valid.json"),
            "numeric-data": run("numeric-data.yml"),
            "unknown-property": run("unknown-property.yml"),
            "duplicate-key": run("duplicate-key.yml"),
            "wrong-api-version": run("wrong-version.yml"),
            "wrong-kind": run("wrong-kind.yml"),
            "multiple": run("multiple.yml"),
            "malformed-second": run("malformed-second.yml"),
            "content-after-end": run("after-end.yml"),
            "late-directive": run("late-directive.yml"),
            "leading-bom-marker": run("leading-bom-marker.yml"),
            "indented-scalar-markers": run("scalar-markers.yml"),
            "oversized": run("oversized.yml"),
            "outside": run("../outside.yml"),
            "linked": run("linked.yml"),
            "wrong-executable": run("valid.yml", wrong),
            "tampered-schema": run("valid.yml", adapter=altered_adapter),
        }
        unchanged = all((workspace / name).read_text() == original for name, original in fixtures.items())
        unchanged = unchanged and (workspace / "linked.yml").readlink() == outside
    assert unchanged
    assert cases["valid"]["exit"] == 0 and cases["valid"]["kubernetes_version"] == "1.35.0", cases
    for name in ("valid-json", "leading-bom-marker", "indented-scalar-markers"):
        assert cases["valid"] == cases[name], cases
    for name, code in (("numeric-data", "configmap-schema"), ("unknown-property", "configmap-schema"),
                       ("duplicate-key", "manifest-structure")):
        assert cases[name]["exit"] == 1 and cases[name]["diagnostic"] == code, cases
    for name in (
        "wrong-api-version", "wrong-kind", "multiple", "malformed-second", "content-after-end",
        "late-directive", "oversized", "outside", "linked", "wrong-executable", "tampered-schema",
    ):
        assert cases[name]["exit"] == 2 and cases[name]["status"] == "refused", cases
    print(json.dumps({"status": "passed", "input_unchanged": unchanged, "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
