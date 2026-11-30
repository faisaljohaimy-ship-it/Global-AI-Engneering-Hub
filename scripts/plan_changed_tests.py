"""Select a local Python test iteration from Git changes and static imports."""

import argparse
import ast
from collections import defaultdict
from importlib.util import resolve_name
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
FULL_COMMAND = ["-m", "unittest", "discover", "-s", "tests", "-v"]
GIT_HARDENING = ("--no-pager", "--no-optional-locks", "-c", "core.fsmonitor=false",
                 "-c", "core.hooksPath=/dev/null", "-c", "core.untrackedCache=false")


def paths(output):
    return {os.fsdecode(path) for path in output.split(b"\0") if path}


def module(path):
    if path.suffix != ".py":
        return None
    parts = path.with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    if parts and all(part.isidentifier() for part in parts):
        return ".".join(parts)
    return None


def imports(tree, package):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            parent = node.module or ""
            if node.level:
                parent = resolve_name("." * node.level + parent, package)
            yield parent
            yield from (f"{parent}.{alias.name}" for alias in node.names if alias.name != "*")


def affected(root, files, changed):
    modules = {str(path): name for path in map(PurePosixPath, files) if (name := module(path))}
    test_modules = {name for path, name in modules.items() if len(name.split(".")) == 2
                    and name.startswith("tests.test_") and (root / path).is_file()}
    if not changed:
        return "none", "no changed files", [], len(test_modules)
    for path in sorted(changed):
        if (path not in modules or not path.startswith(("engineering_os/", "tests/"))
                or PurePosixPath(path).name == "__init__.py" or not (root / path).is_file()):
            return "full", f"change outside the static test index: {path}", [], len(test_modules)

    downstream = defaultdict(set)
    known = set(modules.values())
    try:
        for path, name in sorted(modules.items()):
            source = root / path
            if source.is_symlink() or not source.resolve().is_relative_to(root):
                raise ValueError(f"unsafe source path: {path}")
            tree = ast.parse(source.read_bytes(), filename=path)
            package = name if source.name == "__init__.py" else name.rpartition(".")[0]
            for reference in imports(tree, package):
                candidate = reference
                while candidate:
                    if candidate in known and candidate != name:
                        downstream[candidate].add(name)
                    candidate = candidate.rpartition(".")[0]

        layers = json.loads((root / "governance/layers.json").read_bytes())
        for layer in layers:
            tests = {modules.get(path) for path in layer["tests"]} & test_modules
            for interface in layer["interfaces"]:
                downstream[interface.split(":", 1)[0]].update(tests)
    except (ImportError, KeyError, OSError, SyntaxError, TypeError, ValueError) as error:
        return "full", f"static test index unavailable: {error}", [], len(test_modules)

    selected = set()
    for path in sorted(changed):
        pending = [modules[path]]
        reached = set()
        while pending:
            name = pending.pop()
            if name not in reached:
                reached.add(name)
                pending.extend(downstream[name] - reached)
        tests = reached & test_modules
        if not tests:
            return "full", f"no affected Python test found for {path}", [], len(test_modules)
        selected.update(tests)
    return "selected", "static Python imports and layer test bindings", sorted(selected), len(test_modules)


def plan(root, base):
    options = {"cwd": root, "check": True, "stdout": subprocess.PIPE}
    revision = subprocess.run(
        ["git", *GIT_HARDENING, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}"], **options
    ).stdout.decode().strip()
    untracked = paths(subprocess.run(
        ["git", *GIT_HARDENING, "ls-files", "--others", "--exclude-standard", "-z"], **options
    ).stdout)
    diff = ["git", *GIT_HARDENING, "diff", "--name-only", "--no-renames", "--no-ext-diff", "-z"]
    staged = paths(subprocess.run([*diff, "--cached", revision, "--"], **options).stdout)
    unstaged = paths(subprocess.run([*diff, "--"], **options).stdout)
    changed = staged | unstaged | untracked
    files = paths(subprocess.run(["git", *GIT_HARDENING, "ls-files", "--cached", "-z"], **options).stdout) | untracked
    mode, reason, tests, total = affected(root, files, changed)
    command = {"none": [], "selected": ["-m", "unittest", "-v", *tests], "full": FULL_COMMAND}[mode]
    return {"base": revision, "mode": mode, "reason": reason, "changed": sorted(changed),
            "selected_test_modules": tests, "python_test_modules": total, "python_arguments": command}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="HEAD", help="revision for planning staged and working-tree changes")
    parser.add_argument("--run", action="store_true", help="run the planned Python test command")
    args = parser.parse_args(argv)
    try:
        result = plan(ROOT, args.base)
    except (OSError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"Unable to plan Python tests: {error}\n")
    print(json.dumps(result, indent=2), flush=True)
    if args.run and result["python_arguments"]:
        return subprocess.run([sys.executable, *result["python_arguments"]], cwd=ROOT).returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
