"""Load native GAIE hooks from the operator's pinned hub checkout."""

import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile


MAX_FILES = 128
MAX_SKILLS = 4096
MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024
RUNTIME_PATHS = (
    "engineering_os", "scripts/security_scan.py", "projects/aliases.json", "projects/registry.json",
    "governance/agent-roles.json", "governance/policies/agent-team.json",
    "governance/policies/gaie-routes.json", "governance/policies/master-prompts.json",
    "governance/policies/skill-fabric.json",
    "prompts/MASTER_BUILD.md", "prompts/MASTER_UPGRADE.md",
)


def _git(root, *args, stdin=None):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_ALLOW_PROTOCOL"] = ""
    env["GIT_TERMINAL_PROMPT"] = "0"
    # Offline without the --no-lazy-fetch option, which Git before 2.44 (stock Ubuntu 24.04) rejects with
    # exit 129, so every call failed and routing printed nothing: Git releases that know GIT_NO_LAZY_FETCH
    # honour it, and the empty GIT_ALLOW_PROTOCOL above lets no transport start on any release.
    env["GIT_NO_LAZY_FETCH"] = "1"
    executable = "git"
    if os.name == "nt":
        # Resolve Git before reading the pinned runtime. Never search the active checkout.
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\GitForWindows") as key:
            install, kind = winreg.QueryValueEx(key, "InstallPath")
        if kind != winreg.REG_SZ:
            raise ValueError("Expected a system Git installation")
        git = Path(install) / "cmd" / "git.exe"
        if not git.is_absolute() or not re.fullmatch(r"[A-Za-z]:", git.drive) or not git.is_file():
            raise ValueError("Expected a local Git installation")
        executable = str(git)
    return subprocess.run(
        [executable, "--no-optional-locks", "--no-replace-objects",
         "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-C", root, *args],
        env=env,
        input=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=2,
    ).stdout


def _approved_root():
    root_setting = os.environ.get("GAIE_AUTOMATIC_HUB_ROOT", "")
    revision = os.environ.get("GAIE_AUTOMATIC_HUB_REVISION", "")
    if not root_setting or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision):
        return None
    root = Path(root_setting)
    if not root.is_absolute():
        return None
    root = root.resolve(strict=True)
    repository = Path(os.fsdecode(_git(root, "rev-parse", "--show-toplevel").rstrip(b"\n")))
    if repository.resolve(strict=True) != root:
        return None
    if _git(root, "rev-parse", "--verify", "HEAD").strip() != revision.encode("ascii"):
        return None
    return root, revision


def _skill_inventory(root, revision):
    rows = _git(root, "ls-tree", "-r", "-z", revision, "--", "skills").split(b"\0")[:-1]
    skills = set()
    for row in rows:
        fields, path_bytes = row.split(b"\t", maxsplit=1)
        name = path_bytes.decode("utf-8")
        path = PurePosixPath(name)
        if path.parts[:1] != ("skills",) or len(path.parts) != 3 or path.name != "SKILL.md":
            continue
        mode, kind, object_id = fields.split()
        identifier = path.parts[1]
        if (path.as_posix() != name or identifier in skills
                or not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", identifier)
                or mode not in (b"100644", b"100755") or kind != b"blob"
                or len(object_id) != len(revision) or not re.fullmatch(rb"[0-9a-f]+", object_id)):
            raise ValueError("Invalid pinned skill inventory entry")
        skills.add(identifier)
        if len(skills) > MAX_SKILLS:
            raise ValueError("Pinned skill inventory exceeds its limit")
    return frozenset(skills)


def _snapshot(root, revision, destination):
    skills = _skill_inventory(root, revision)
    rows = _git(root, "ls-tree", "-r", "-l", "-z", revision, "--", *RUNTIME_PATHS).split(b"\0")[:-1]
    files = {}
    total = 0
    for row in rows:
        fields, path_bytes = row.split(b"\t", maxsplit=1)
        mode, kind, object_id, size_text = fields.split()
        name = path_bytes.decode("utf-8")
        path = PurePosixPath(name)
        if (mode not in (b"100644", b"100755") or kind != b"blob"
                or path.is_absolute() or ".." in path.parts or "\\" in name
                or path.as_posix() != name or path in files
                or len(object_id) != len(revision) or not re.fullmatch(rb"[0-9a-f]+", object_id)):
            raise ValueError("Invalid runtime snapshot entry")
        size = int(size_text)
        total += size
        if size < 0 or total > MAX_SNAPSHOT_BYTES:
            raise ValueError("Runtime snapshot size outside limits")
        files[path] = object_id, size
    if not 1 <= len(files) <= MAX_FILES:
        raise ValueError("Runtime snapshot file count outside limits")
    if PurePosixPath("engineering_os/automatic_hooks.py") not in files:
        raise ValueError("Pinned runtime has no native hook entrypoint")

    requested = b"".join(object_id + b"\n" for object_id, _ in files.values())
    data = io.BytesIO(_git(root, "cat-file", "--batch", stdin=requested))
    algorithm = "sha1" if len(revision) == 40 else "sha256"
    for path, (object_id, size) in files.items():
        size_bytes = str(size).encode("ascii")
        if data.readline(128) != object_id + b" blob " + size_bytes + b"\n":
            raise ValueError("Pinned runtime object metadata differs")
        content = data.read(size)
        digest = hashlib.new(algorithm, b"blob " + size_bytes + b"\0" + content).hexdigest().encode("ascii")
        if digest != object_id or data.read(1) != b"\n":
            raise ValueError("Pinned runtime object contents differ")
        target = destination.joinpath(*path.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    if data.read(1):
        raise ValueError("Unexpected trailing runtime object data")
    return skills


def main():
    try:
        approved = _approved_root()
        if approved is None:
            return
        root, revision = approved
        with tempfile.TemporaryDirectory(prefix="gaie-hook-runtime-") as location:
            snapshot = Path(location)
            skills = _snapshot(root, revision, snapshot)
            sys.path.append(location)
            from engineering_os.skill_fabric import bind_pinned_inventory
            from engineering_os.automatic_hooks import main as run_hook
            bind_pinned_inventory(skills)
            run_hook(hub_root=root)
    except (ImportError, OSError, subprocess.SubprocessError, ValueError):
        return


if __name__ == "__main__":
    main()
