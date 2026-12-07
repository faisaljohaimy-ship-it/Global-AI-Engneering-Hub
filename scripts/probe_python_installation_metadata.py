"""Install private synthetic wheels, then prove installed metadata parity and drift."""

import argparse
from base64 import urlsafe_b64encode
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile


def package(wheels, module, version):
    dist = f"{module}-{version}"
    info = f"{dist}.dist-info"
    entries = {
        f"{module}/__init__.py": b"raise AssertionError('metadata inspection must not import installed packages')\n",
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: {module}\nVersion: {version}\n".encode(),
        f"{info}/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    record = StringIO(newline="")
    writer = csv.writer(record)
    for name, payload in entries.items():
        digest = urlsafe_b64encode(sha256(payload).digest()).rstrip(b"=").decode()
        writer.writerow([name, f"sha256={digest}", len(payload)])
    writer.writerow([f"{info}/RECORD", "", ""])
    entries[f"{info}/RECORD"] = record.getvalue().encode()
    target = wheels / f"{dist}-py3-none-any.whl"
    with ZipFile(target, "w") as wheel:
        for name, payload in entries.items():
            wheel.writestr(name, payload)
    return f"{module}=={version} --hash=sha256:{sha256(target.read_bytes()).hexdigest()}"


def fixture(wheel, folder):
    wheels = folder / "wheels"
    wheels.mkdir()
    site = folder / "site"
    site.mkdir()
    requirements = [package(wheels, "f1_fixture_one", "1.0.0"), package(wheels, "f1_fixture_two", "2.0.0")]
    (wheels / "synthetic.lock").write_text("\n".join(requirements) + "\n", encoding="utf-8")
    base = Path(sys.base_prefix).resolve(strict=True)
    interpreter = Path(sys._base_executable).resolve(strict=True)
    run = subprocess.run(
        ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
         "--dev", "/dev", "--tmpfs", "/tmp", "--setenv", "HOME", "/tmp",
         "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
         "--ro-bind", str(base), str(base), "--ro-bind", str(wheel), "/tool/pip.whl",
         "--ro-bind", str(wheels), "/input/wheels", "--bind", str(site), "/output/site",
         "--setenv", "PYTHONPATH", "/tool/pip.whl", "--setenv", "PIP_CONFIG_FILE", "/dev/null",
         str(interpreter), "-B", "-P", "-S", "-m", "pip", "--isolated", "--disable-pip-version-check",
         "install", "--no-index", "--only-binary=:all:", "--no-compile", "--no-deps", "--require-hashes",
         "--find-links", "/input/wheels", "--target", "/output/site", "-r", "/input/wheels/synthetic.lock"],
        capture_output=True, text=True, timeout=25, check=False,
    )
    if run.returncode:
        raise RuntimeError(f"synthetic wheel installation failed: {run.stdout} {run.stderr}")
    return site


def verify(wheel, tool, folder, expected, code):
    contract = folder / "expected.json"
    contract.write_text(json.dumps(expected), encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-B", str(tool), "--wheel", str(wheel), "--workspace", str(folder),
         "--site", "site", "--expected", contract.name],
        capture_output=True, text=True, timeout=20, check=False,
    )
    result = json.loads(run.stdout)
    if run.returncode != code:
        raise RuntimeError(f"unexpected pip metadata verdict: {run.stdout} {run.stderr}")
    return {"exit": run.returncode, **result}


def probe(wheel, tool):
    with tempfile.TemporaryDirectory(prefix="f1-pip-inspect-") as scratch:
        folder = Path(scratch)
        site = fixture(wheel, folder)
        metadata = {path: path.read_bytes() for path in site.glob("*.dist-info/METADATA")}
        match = {"f1-fixture-one": "1.0.0", "f1-fixture-two": "2.0.0"}
        different = {"f1_fixture_one": "0.9.0", "f1-missing": "1.0.0"}
        cases = {
            "inventory-match": verify(wheel, tool, folder, match, 0),
            "inventory-replay": verify(wheel, tool, folder, match, 0),
            "inventory-drift": verify(wheel, tool, folder, different, 1),
        }
        drift = cases["inventory-drift"]
        if (drift["missing"], drift["unexpected"], drift["changed"]) != (
            ["f1-missing"], ["f1-fixture-two"], ["f1-fixture-one"]
        ):
            raise RuntimeError(f"inventory drift categories did not match: {drift}")
        if cases["inventory-match"] != cases["inventory-replay"]:
            raise RuntimeError("repeat inventory report differs")
        if len(metadata) != 2 or any(path.read_bytes() != contents for path, contents in metadata.items()):
            raise RuntimeError("installed metadata changed during inspection")
    return {"status": "passed", "cases": cases, "installed_metadata_unchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/pip-installation-inventory/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.wheel.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
