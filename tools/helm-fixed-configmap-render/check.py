"""Verify deterministic local Helm rendering of one fixed synthetic ConfigMap chart.

SPDX-License-Identifier: MIT
"""

import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory


VERSION = "4.3.2"
BINARY_BYTES = 66314400
BINARY_SHA256 = "876242ea89b1fc07692e179d9abdc47028979fb64b20d85448e85193c8b04931"
KUBERNETES_VERSION = "1.35.0"
CHART = b"apiVersion: v2\nname: f1-render-proof\nversion: 0.1.0\ntype: application\n"
TEMPLATE = b"""apiVersion: v1
kind: ConfigMap
metadata:
  name: {{ .Release.Name }}
  namespace: {{ .Release.Namespace }}
data:
  message: {{ .Values.message | quote }}
"""
ALPHA = "SYNTHETIC_ALPHA"
BETA = "SYNTHETIC_BETA"
EXPECTED = (
    b"---\n# Source: f1-render-proof/templates/configmap.yaml\napiVersion: v1\n"
    b"kind: ConfigMap\nmetadata:\n  name: f1-fixture\n  namespace: f1-offline\n"
    b'data:\n  message: "%s"\n\n'
)


def verified_binary(path):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    stream = os.fdopen(os.open(path, flags), "rb")
    try:
        info = os.fstat(stream.fileno())
        read_only_mount = os.fstatvfs(stream.fileno()).f_flag & os.ST_RDONLY
        if (
            not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != BINARY_BYTES
            or info.st_mode & 0o022 or (info.st_mode & 0o200 and not read_only_mount)
            or file_digest(stream, "sha256").hexdigest() != BINARY_SHA256
        ):
            raise ValueError("expected the reviewed read-only Helm executable")
    except BaseException:
        stream.close()
        raise
    return stream


def render(descriptor, chart, values):
    command = [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--chdir", "/tmp",
        "--setenv", "HOME", "/tmp",
        "--ro-bind", f"/proc/self/fd/{descriptor}", "/helm",
        "--ro-bind", str(chart), "/chart", "--ro-bind", str(values), "/values.json",
        "--", "/helm", "template", "f1-fixture", "/chart",
        "--namespace", "f1-offline", "--kube-version", KUBERNETES_VERSION,
        "--dry-run=client", "--no-hooks", "--skip-tests", "--enable-dns=false",
        "--verify=false", "--dependency-update=false", "--show-only", "templates/configmap.yaml",
        "--values", "/values.json",
    ]
    result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                            check=False, timeout=15, pass_fds=(descriptor,))
    if result.returncode != 0 or result.stderr:
        raise ValueError("the fixed Helm fixture did not render")
    return result.stdout


def render_pair(binary):
    with verified_binary(binary) as runtime, TemporaryDirectory(prefix="f1-helm-proof-") as folder:
        path = Path(folder)
        chart = path / "chart"
        templates = chart / "templates"
        templates.mkdir(parents=True)
        (chart / "Chart.yaml").write_bytes(CHART)
        (templates / "configmap.yaml").write_bytes(TEMPLATE)
        outputs = {}
        for name, value in (("alpha", ALPHA), ("beta", BETA)):
            values = path / f"{name}.json"
            values.write_text(json.dumps({"message": value}) + "\n", encoding="utf-8")
            first = render(runtime.fileno(), chart, values)
            if first != render(runtime.fileno(), chart, values) or first != EXPECTED % value.encode("ascii"):
                raise ValueError("render differed from the exact fixed ConfigMap contract")
            outputs[name] = first
    return outputs


def summarize(outputs):
    return {
        "status": "passed", "helm_version": VERSION, "kubernetes_capabilities": KUBERNETES_VERSION,
        "same_values_byte_stable": True, "changed_field": "data.message",
        "renders": {name: sha256(content).hexdigest() for name, content in outputs.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--helm", required=True, type=Path)
    args = parser.parse_args()
    try:
        report = summarize(render_pair(args.helm))
    except (ValueError, OSError, subprocess.SubprocessError):
        print(json.dumps({"status": "refused", "reason": "reviewed Helm runtime or fixed render unavailable"}))
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
