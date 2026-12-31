"""Report static breaking changes between two approved revisions of one Python module."""

import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import re
import stat
import tempfile


VERSION = "2.4.1"
MAX_BYTES = 512 * 1024
MODULE_NAME = re.compile(r"[A-Za-z_]\w*[.]py", re.ASCII)


def read_source(workspace, candidate):
    source = workspace / candidate
    if not MODULE_NAME.fullmatch(source.name) or not source.parent.resolve(strict=True).is_relative_to(workspace):
        raise ValueError("Expected a Python module inside the approved workspace.")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("Expected a regular Python file no larger than 512 KiB.")
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("The Python file exceeded 512 KiB while it was being read.")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path, help="Operator-authorized source root")
    parser.add_argument("baseline", type=Path, help="Earlier module inside the approved workspace")
    parser.add_argument("candidate", type=Path, help="Proposed module inside the approved workspace")
    args = parser.parse_args()
    if args.baseline.name != args.candidate.name:
        parser.error("Both revisions must use the same module name.")
    try:
        workspace = args.workspace.resolve(strict=True)
        baseline = read_source(workspace, args.baseline)
        candidate = read_source(workspace, args.candidate)
        if importlib.metadata.version("griffelib") != VERSION:
            parser.error(f"Expected griffelib {VERSION} in the isolated tool environment.")
    except (OSError, ValueError, importlib.metadata.PackageNotFoundError) as error:
        parser.error(str(error))

    import griffe

    try:
        with tempfile.TemporaryDirectory(prefix="f1-python-api-") as folder:
            modules = []
            for label, data in (("baseline", baseline), ("candidate", candidate)):
                directory = Path(folder) / label
                directory.mkdir()
                source = directory / args.baseline.name
                source.write_bytes(data)
                modules.append(griffe.load(
                    source.stem, search_paths=[directory], allow_inspection=False, try_relative_path=False,
                    submodules=False, resolve_aliases=False, store_source=False,
                ))
            findings = [
                {"object": finding.obj.path, "kind": finding.kind.name}
                for finding in griffe.find_breaking_changes(*modules)
            ]
    except (OSError, SyntaxError, ModuleNotFoundError, griffe.GriffeError) as error:
        parser.error(str(error))
    print(json.dumps({"module": args.baseline.stem, "breakages": findings}, sort_keys=True))
    return int(bool(findings))


if __name__ == "__main__":
    raise SystemExit(main())
