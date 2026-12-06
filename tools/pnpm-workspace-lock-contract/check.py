"""Compare declared workspace links with pnpm's offline lockfile-only graph."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile


VERSION = "12.26.0"
BINARY_BYTES = 61_360_464
BINARY_SHA256 = "9eeacf1b4b73262b0cc5cc4ebbb0683529ff8aeb886bf10caf0ed11b60713342"
ROOT_PROJECT = "f1-local-workspace"
NAME = re.compile(r"[a-z][a-z0-9-]{0,62}")
RELEASE = re.compile(r"[0-9]{1,8}\.[0-9]{1,8}\.[0-9]{1,8}")
DEPENDENCY_FIELDS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")


def regular(path, maximum):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    file = os.fdopen(os.open(path, flags), "rb")
    info = os.fstat(file.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_size > maximum:
        file.close()
        raise ValueError("Expected a regular input within its byte limit.")
    return file


def input_bytes(workspace, path, suffix, maximum):
    source = workspace / path
    parent = source.parent.resolve(strict=True)
    if path.is_absolute() or source.suffix != suffix or not parent.is_relative_to(workspace):
        raise ValueError("Expected a relative input inside the approved workspace.")
    with regular(parent / source.name, maximum) as file:
        content = file.read(maximum + 1)
    if len(content) > maximum:
        raise ValueError("Input grew beyond its byte limit.")
    return content


def unique_keys(entries):
    result = {}
    for key, value in entries:
        if key in result:
            raise ValueError("Duplicate JSON field in workspace contract.")
        result[key] = value
    return result


def contract(content):
    data = json.loads(content, object_pairs_hook=unique_keys)
    if (not isinstance(data, dict) or set(data) != {"packages"} or not isinstance(data["packages"], dict)
            or not 1 <= len(data["packages"]) <= 16):
        raise ValueError("Expected a workspace contract with one to sixteen packages.")
    packages = data["packages"]
    for name, entry in packages.items():
        if not NAME.fullmatch(name) or name == ROOT_PROJECT or not isinstance(entry, dict) or set(entry) != {"version", "links"}:
            raise ValueError("Each package needs a slug, version, and links.")
        version, links = entry["version"], entry["links"]
        if (not isinstance(version, str) or not RELEASE.fullmatch(version) or not isinstance(links, list)
                or not all(isinstance(link, str) and link in packages and link != name for link in links)
                or len(set(links)) != len(links)):
            raise ValueError("Links must identify distinct local workspace packages and versions must be numeric releases.")
    return packages


def list_graph(binary, lock, packages):
    bwrap = shutil.which("bwrap", path=os.defpath)
    if bwrap is None:
        raise ValueError("Bubblewrap is required for the empty offline filesystem.")
    with regular(binary, BINARY_BYTES) as executable, tempfile.TemporaryDirectory(prefix="f1-pnpm-lock-") as folder:
        info = os.fstat(executable.fileno())
        if (info.st_size != BINARY_BYTES or info.st_mode & 0o222
                or hashlib.file_digest(executable, "sha256").hexdigest() != BINARY_SHA256):
            raise ValueError("Expected the exact reviewed read-only pnpm executable.")
        workspace = Path(folder)
        (workspace / "package.json").write_text(json.dumps({"name": ROOT_PROJECT, "private": True}), encoding="utf-8")
        (workspace / "pnpm-workspace.yaml").write_text('packages:\n  - "packages/*"\n', encoding="utf-8")
        (workspace / "pnpm-lock.yaml").write_bytes(lock)
        for name, entry in packages.items():
            location = workspace / "packages" / name
            location.mkdir(parents=True)
            manifest = {"name": name, "private": True, "version": entry["version"],
                        "dependencies": {link: "workspace:*" for link in entry["links"]}}
            (location / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
        descriptor = executable.fileno()
        result = subprocess.run(
            [bwrap, "--die-with-parent", "--unshare-all", "--new-session", "--clearenv", "--tmpfs", "/",
             "--dev", "/dev", "--dir", "/tool", "--dir", "/wk", "--dir", "/home", "--tmpfs", "/tmp",
             "--ro-bind", f"/proc/self/fd/{descriptor}", "/tool/pnpm", "--ro-bind", str(workspace), "/wk", "--chdir", "/wk",
             "--setenv", "HOME", "/home", "--setenv", "CI", "true", "--setenv", "PNPM_HOME", "/home",
             "--setenv", "XDG_CONFIG_HOME", "/home", "--setenv", "NPM_CONFIG_USERCONFIG", "/dev/null",
             "--setenv", "NPM_CONFIG_GLOBALCONFIG", "/dev/null",
             "/tool/pnpm", "--recursive", "list", "--lockfile-only", "--json", "--depth", "0"],
            cwd="/", env={"PATH": os.defpath}, pass_fds=(descriptor,), timeout=15, capture_output=True, check=False,
        )
        if result.returncode or (workspace / "node_modules").exists():
            raise ValueError("The pinned pnpm lockfile-only graph could not be read.")
    return json.loads(result.stdout)


def compare(rows, packages):
    if not isinstance(rows, list) or len(rows) != len(packages) + 1:
        raise ValueError("Unexpected pnpm workspace graph shape.")
    expected = {name: {"dependencies": {link: {"from": link, "path": f"/wk/packages/{link}", "version": f"link:../{link}"}
                                         for link in entry["links"]}}
                for name, entry in packages.items()}
    expected[ROOT_PROJECT] = {"dependencies": {}}
    differences = []
    found = set()
    for row in rows:
        name = row["name"]
        if name not in expected or name in found:
            raise ValueError("Unexpected or duplicate pnpm importer.")
        found.add(name)
        actual = {key: row[key] for key in DEPENDENCY_FIELDS if row.get(key)}
        if not actual:
            actual = {"dependencies": {}}
        if actual != expected[name]:
            differences.append(name)
    return sorted(differences)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--pnpm", type=Path, required=True)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("lockfile", type=Path)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        lock = input_bytes(workspace, args.lockfile, ".yaml", 128 * 1024)
        packages = contract(input_bytes(workspace, args.contract, ".json", 16 * 1024))
        differences = compare(list_graph(args.pnpm, lock, packages), packages)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps({"matched": not differences, "mismatched_importers": differences, "package_count": len(packages),
                      "expected_links": sum(len(entry["links"]) for entry in packages.values()),
                      "lock_sha256": hashlib.sha256(lock).hexdigest(), "version": VERSION}, sort_keys=True))
    return int(bool(differences))


if __name__ == "__main__":
    raise SystemExit(main())
