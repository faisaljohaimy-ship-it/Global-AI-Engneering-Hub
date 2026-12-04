"""Create static wheel metadata and exercise consistent and incompatible resolution."""

import argparse
from base64 import urlsafe_b64encode
import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import venv
from zipfile import ZipFile


def wheel(folder, package, version, deps=()):
    module = package.replace("-", "_")
    stem = f"{module}-{version}"
    metadata = f"Metadata-Version: 2.1\nName: {package}\nVersion: {version}\n"
    metadata += "".join(f"Requires-Dist: {requirement}\n" for requirement in deps)
    prefix = f"{stem}.dist-info"
    members = {
        f"{module}/__init__.py": b"raise RuntimeError('resolution must never import a fixture wheel')\n",
        f"{prefix}/METADATA": metadata.encode(),
        f"{prefix}/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    record = StringIO(newline="")
    writer = csv.writer(record)
    for name, payload in members.items():
        digest = urlsafe_b64encode(sha256(payload).digest()).rstrip(b"=").decode()
        writer.writerow([name, f"sha256={digest}", len(payload)])
    writer.writerow([f"{prefix}/RECORD", "", ""])
    members[f"{prefix}/RECORD"] = record.getvalue().encode()
    with ZipFile(folder / f"{stem}-py3-none-any.whl", "w") as stream:
        for name, payload in members.items():
            stream.writestr(name, payload)


def verify(binary, tool, workspace, lines, code, expected_status, *, timeout=25, interpreter=sys.executable):
    source = workspace / "requirements.in"
    source.write_text(lines, encoding="utf-8")
    run = subprocess.run(
        [str(interpreter), "-B", str(tool), "--binary", str(binary), "--workspace", str(workspace),
         "--requirements", source.name, "--wheelhouse", "wheelhouse"],
        capture_output=True, text=True, timeout=timeout, check=False,
    )
    result = json.loads(run.stdout)
    if (run.returncode, result["status"]) != (code, expected_status):
        raise RuntimeError(f"unexpected uv verdict: {run.stdout} {run.stderr}")
    if source.read_text(encoding="utf-8") != lines:
        raise RuntimeError("dependency resolution modified the pin input")
    return {"exit": run.returncode, **result}


def probe(binary, tool):
    with tempfile.TemporaryDirectory(prefix="f1-uv-resolution-") as folder:
        root = Path(folder)
        workspace = root / "inputs"
        workspace.mkdir()
        wheelhouse = workspace / "wheelhouse"
        wheelhouse.mkdir()
        wheel(wheelhouse, "f1-root", "1.0.0", ("f1-leaf==1.0.0",))
        wheel(wheelhouse, "f1-addon", "1.0.0", ("f1-leaf>=1.0.0,<2.0.0",))
        wheel(wheelhouse, "f1-addon", "2.0.0", ("f1-leaf==2.0.0",))
        wheel(wheelhouse, "f1-leaf", "1.0.0")
        wheel(wheelhouse, "f1-leaf", "2.0.0")
        original = {path: sha256(path.read_bytes()).hexdigest() for path in wheelhouse.iterdir()}
        candidate = "f1-root==1.0.0\nf1-addon==1.0.0\n"
        clean = verify(binary, tool, workspace, candidate, 0, "passed")
        cases = {
            "compatible": clean,
            "repeat-compatible": verify(binary, tool, workspace, candidate, 0, "passed"),
            "other-branch-compatible": verify(binary, tool, workspace, "f1-addon==2.0.0\n", 0, "passed"),
            "transitive-conflict": verify(binary, tool, workspace, candidate.replace("addon==1", "addon==2"),
                                           1, "no-solution"),
            "options-rejected": verify(binary, tool, workspace, candidate + "--find-links ./other\n", 2, "unavailable"),
        }
        fifo = workspace / "not-uv.fifo"
        os.mkfifo(fifo)
        cases["fifo-rejected-within-3s"] = verify(fifo, tool, workspace, candidate, 2, "unavailable", timeout=3)
        if cases["fifo-rejected-within-3s"].get("reason") != "uv executable must be a regular file of the reviewed size":
            raise RuntimeError("the FIFO was not refused by executable validation")
        linked = workspace / "linked-uv"
        linked.symlink_to(binary)
        cases["binary-symlink-rejected"] = verify(linked, tool, workspace, candidate, 2, "unavailable", timeout=3)
        if cases["binary-symlink-rejected"].get("reason") != "uv executable must not be a symbolic link":
            raise RuntimeError("the symbolic link was not refused by executable validation")
        environment = root / "external-venv"
        venv.EnvBuilder(with_pip=False, symlinks=False).create(environment)
        copied_interpreter = environment / "bin" / "python"
        if (copied_interpreter.is_symlink() or copied_interpreter.samefile(sys._base_executable)
                or copied_interpreter.resolve().is_relative_to(Path(sys.base_prefix).resolve())):
            raise RuntimeError("venv interpreter must be a separate executable outside the base installation")
        cases["copied-venv-compatible"] = verify(
            binary, tool, workspace, candidate, 0, "passed", interpreter=copied_interpreter,
        )
        if cases["copied-venv-compatible"] != clean:
            raise RuntimeError("venv invocation did not resolve against the same base interpreter")
        if clean["pins"] != ["f1-addon==1.0.0", "f1-leaf==1.0.0", "f1-root==1.0.0"] or clean != cases["repeat-compatible"]:
            raise RuntimeError(f"unexpected or unstable local pins: {clean}")
        if cases["other-branch-compatible"]["pins"] != ["f1-addon==2.0.0", "f1-leaf==2.0.0"]:
            raise RuntimeError("the conflicting candidate was not independently resolvable")
        if any(sha256(path.read_bytes()).hexdigest() != digest for path, digest in original.items()):
            raise RuntimeError("resolver modified a wheel")
    return {"status": "passed", "cases": cases, "wheel_artifacts_unchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/uv-offline-resolution/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.binary.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
