"""Check one synthetic Python package dependency range with offline pipdeptree."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


VERSION = "3.1.1"
NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
NUMBER = r"(?:0|[1-9][0-9]{0,3})"
RELEASE = re.compile(rf"{NUMBER}(?:\.{NUMBER}){{2}}")
WHEELS = {
    "pipdeptree-3.1.1-py3-none-any.whl": "1873ba077ae8faf656257357dbe88b9e09f85d63891355b48b93600ab819f479",
    "packaging-26.4-py3-none-any.whl": "81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2",
}
RUNTIME = {
    "/usr/bin/python3.13": "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9",
    "/lib/x86_64-linux-gnu/libc.so.6": "9792e3cbb541c8f44c7acf5f14f4022ea62998ecc787d326bed4d8b6547dfd92",
    "/lib/x86_64-linux-gnu/libm.so.6": "6d567d53e895273ca14a1f9dc164fc6c8d39aed2f60aa46a733c2784228915f3",
    "/lib/x86_64-linux-gnu/libz.so.1": "6c13931760210e8b391b63a337dfe4071346c4ad6e3827694edb7b6989bb16dd",
    "/lib/x86_64-linux-gnu/libexpat.so.1": "36e7e50d21edcabed383bfddc594bb261c1c7cce456afdf23c5f53e849cda67c",
    "/lib64/ld-linux-x86-64.so.2": "c8438e4fde1934e61c88311633f00949ff645d5c04cdb8671fa3d78164d2f307",
}


def bounded(path, maximum):
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(descriptor, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > maximum:
            raise ValueError("Expected a bounded regular input without hard links.")
        data = source.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("Input exceeded its byte limit.")
    return data


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Use each dependency contract field once.")
    return result


def parse_contract(workspace, filename):
    if filename.is_absolute() or ".." in filename.parts or filename.suffix != ".json":
        raise ValueError("Use a relative JSON contract within the approved workspace.")
    parent = (workspace / filename).parent.resolve(strict=True)
    if not parent.is_relative_to(workspace):
        raise ValueError("Use a relative JSON contract within the approved workspace.")
    data = json.loads(bounded(parent / filename.name, 4096), object_pairs_hook=unique_fields)
    keys = {"package", "dependency", "installed", "minimum", "before"}
    if not isinstance(data, dict) or set(data) != keys or any(not isinstance(value, str) for value in data.values()):
        raise ValueError("Expected one package, dependency, installed release and two range limits.")
    names = (data["package"], data["dependency"])
    if names[0] == names[1] or not all(len(name) <= 40 and NAME.fullmatch(name) for name in names):
        raise ValueError("Use distinct simple lowercase package names.")
    if not all(RELEASE.fullmatch(data[key]) for key in ("installed", "minimum", "before")):
        raise ValueError("Use stable three-part numeric releases.")
    lower = tuple(map(int, data["minimum"].split(".")))
    upper = tuple(map(int, data["before"].split(".")))
    if lower >= upper:
        raise ValueError("The upper release limit must follow the lower limit.")
    return data


def metadata(root, name, version, requirement=""):
    folder = root / f"{name.replace('-', '_')}-{version}.dist-info"
    folder.mkdir()
    (folder / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n{requirement}\n",
        encoding="ascii",
    )


def check(runtime, contract):
    with tempfile.TemporaryDirectory(prefix="f1-pipdeptree-") as temporary:
        root = Path(temporary)
        options = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
        for name, expected in RUNTIME.items():
            if sha256(bounded(Path(name).resolve(strict=True), 8 * 1024 * 1024)).hexdigest() != expected:
                raise ValueError("CPython or a runtime library differs from the reviewed Debian build.")
            options.extend(("--ro-bind", name, name))
        for name, expected in WHEELS.items():
            data = bounded(runtime / name, 256 * 1024)
            if sha256(data).hexdigest() != expected:
                raise ValueError("A Python wheel differs from its reviewed digest.")
            (root / name).write_bytes(data)
            options.extend(("--ro-bind", str(root / name), f"/runtime/{name}"))
        fixture = root / "fixture"
        fixture.mkdir()
        dependency = contract["dependency"]
        requirement = f"Requires-Dist: {dependency}>={contract['minimum']},<{contract['before']}"
        metadata(fixture, contract["package"], "1.0.0", requirement)
        metadata(fixture, dependency, contract["installed"])
        invoke = (
            f"import sys; sys.path[:0] = {['/runtime/' + name for name in WHEELS]!r}; "
            "from pipdeptree.__main__ import main; raise SystemExit(main())"
        )
        process = subprocess.run(
            [*options, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
             "--ro-bind", str(fixture), "/fixture", "--tmpfs", "/tmp",
             "--setenv", "HOME", "/tmp", "--setenv", "LC_ALL", "C.UTF-8", "--chdir", "/",
             "--", "/usr/bin/python3.13", "-I", "-S", "-B", "-c", invoke,
             "--path", "/fixture", "--warn", "fail"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
            env={"PATH": "/usr/bin:/bin"}, timeout=8,
        )
    seen = f"{dependency} [required:" in process.stdout and f"installed: {contract['installed']}]" in process.stdout
    warned = "Possibly conflicting dependencies found" in process.stderr
    if not seen or process.returncode not in (0, 1) or warned != bool(process.returncode):
        raise ValueError("The pinned pipdeptree check did not return the expected graph and diagnostic.")
    return process.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("contract", type=Path)
    args = parser.parse_args()
    try:
        data = parse_contract(args.workspace.resolve(strict=True), args.contract)
        exit_code = check(args.runtime, data)
    except (OSError, RecursionError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps({"version": VERSION, "matched": exit_code == 0, "package": data["package"],
                      "dependency": data["dependency"], "installed": data["installed"]}, sort_keys=True))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
