"""Replay the fixed Helm A/B proof and check both outputs with the reviewed ConfigMap schema."""

import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "tools/helm-fixed-configmap-render/check.py"
DEFAULT_SCHEMA_ADAPTER = ROOT / "tools/kubeconform-configmap/check.py"
SCHEMA_ADAPTER_SHA256 = "20652d08cc50f59d1298a7b84f170a3fdeb45662c742e51262abac57a6911519"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("helm", type=Path)
    parser.add_argument("kubeconform", type=Path)
    parser.add_argument("--configmap-check", default=DEFAULT_SCHEMA_ADAPTER, type=Path)
    args = parser.parse_args()
    if sha256(args.configmap_check.read_bytes()).hexdigest() != SCHEMA_ADAPTER_SHA256:
        raise SystemExit("The probe requires the exact reviewed ConfigMap validator.")
    spec = importlib.util.spec_from_file_location("helm_fixed_configmap_render", ADAPTER)
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    outputs = checker.render_pair(args.helm)
    assert outputs["alpha"] != outputs["beta"]
    report = checker.summarize(outputs)
    with TemporaryDirectory(prefix="f1-helm-schema-proof-") as directory:
        workspace = Path(directory)
        schema_checks = {}
        for name, data in outputs.items():
            relative = name + ".yml"
            (workspace / relative).write_bytes(data)
            command = [
                sys.executable, "-I", "-B", args.configmap_check,
                "--workspace", workspace, "--kubeconform", args.kubeconform, relative,
            ]
            result = subprocess.run(
                command, cwd=workspace, capture_output=True, timeout=25, text=True, check=False,
                env={"HOME": directory, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
            )
            verdict = json.loads(result.stdout)
            assert result.returncode == 0 and verdict["status"] == "passed" and not result.stderr, verdict
            assert (workspace / relative).read_bytes() == data
            schema_checks[name] = verdict
        wrong = workspace / "not-helm"
        wrong.write_bytes(b"synthetic incorrect release")
        result = subprocess.run([sys.executable, "-I", "-B", ADAPTER, "--helm", wrong],
                                capture_output=True, timeout=10, text=True, check=False)
        assert result.returncode == 2 and json.loads(result.stdout)["status"] == "refused"
    report.update(schema_checks=schema_checks, wrong_binary_exit=2, inputs_unchanged=True)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
