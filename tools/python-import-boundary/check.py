"""Check ordered imports of one authorized Python package using Import Linter."""

import argparse
import importlib.metadata
import importlib.util
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


MODULE = re.compile(r"[A-Za-z_]\w*", re.ASCII)
MAX_FILE = 1024 * 1024
MAX_TOTAL = 16 * MAX_FILE


def refuse_unreadable_directory(error):
    raise error


def copy_python_sources(package, destination):
    total = count = 0
    for inspected, (folder, directories, files) in enumerate(
        package.walk(on_error=refuse_unreadable_directory, follow_symlinks=False), start=1,
    ):
        if inspected > 1000:
            raise ValueError("The Python source snapshot exceeds its directory limit.")
        target = destination / folder.relative_to(package)
        target.mkdir(exist_ok=True)
        directories[:] = sorted(name for name in directories if MODULE.fullmatch(name))
        for name in sorted(files):
            source = folder / name
            if MODULE.fullmatch(name) and source.is_symlink():
                raise ValueError(f"Linked module path is outside the parser scope: {source.relative_to(package)}")
            if not name.endswith(".py"):
                continue
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            with os.fdopen(os.open(source, flags), "rb") as file:
                info = os.fstat(file.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE:
                    raise ValueError(f"Expected regular Python source at {source.relative_to(package)} under 1 MiB.")
                content = file.read(MAX_FILE + 1)
            total += len(content)
            count += 1
            if len(content) > MAX_FILE or total > MAX_TOTAL or count > 1000:
                raise ValueError("The Python source snapshot exceeds its file or byte limit.")
            (target / name).write_bytes(content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path, help="Operator-authorized source root")
    parser.add_argument("--source-root", default=Path("."), type=Path, help="Package parent inside the workspace")
    parser.add_argument("--package", required=True, help="Top-level package name")
    parser.add_argument("--layers", required=True, nargs="+", help="Relative modules or packages, from upper to lower")
    args = parser.parse_args()
    if not MODULE.fullmatch(args.package) or args.package in sys.stdlib_module_names:
        parser.error("Expected a non-standard top-level package name.")
    if not 2 <= len(args.layers) <= 12 or len(set(args.layers)) != len(args.layers):
        parser.error("Expected between 2 and 12 distinct layers.")
    if any(not all(MODULE.fullmatch(part) for part in layer.split(".")) for layer in args.layers):
        parser.error("Layer names must contain only Python module path components.")
    try:
        workspace = args.workspace.resolve(strict=True)
        source = (workspace / args.source_root).resolve(strict=True)
        package = source / args.package
        if not source.is_relative_to(workspace) or package.is_symlink() or not package.is_dir():
            parser.error("Expected a top-level package inside the authorized workspace.")
        if not (package / "__init__.py").is_file():
            parser.error("The selected package requires a regular __init__.py file.")
        if importlib.util.find_spec(args.package) is not None:
            parser.error("The package shadows a module in the isolated tool environment.")
        for distribution, version in (("import-linter", "2.17"), ("grimp", "3.20")):
            if importlib.metadata.version(distribution) != version:
                parser.error(f"Expected {distribution} {version} in the isolated tool environment.")
        with tempfile.TemporaryDirectory(prefix="f1-import-boundary-") as folder:
            snapshot = Path(folder)
            copy_python_sources(package, snapshot / args.package)
            config = snapshot / "architecture.ini"
            config.write_text(
                f"[importlinter]\nroot_package = {args.package}\n"
                "[importlinter:contract:architecture]\nname = Ordered package imports\ntype = layers\nlayers =\n"
                + "".join(f"    {args.package}.{layer}\n" for layer in args.layers),
                encoding="utf-8",
            )
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-c", "from importlinter.cli import lint_imports_command; lint_imports_command()",
                 "--no-logo", "--no-cache", str(config)],
                cwd=snapshot, env={"HOME": folder, "LANG": "C.UTF-8", "NO_COLOR": "1"}, timeout=30,
            )
            return result.returncode
    except (OSError, ValueError, importlib.metadata.PackageNotFoundError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
