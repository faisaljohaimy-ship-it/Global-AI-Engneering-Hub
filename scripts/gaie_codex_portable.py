#!/usr/bin/env python3
"""Install, verify or remove portable GAIE skills and native Codex agents.

The gaie-factory pack controls the file list. Both hosts use the same verified
MASTER bytes and portable tools. Codex receives host-specific entry instructions
plus the original skill as reference. No user config, MCP credentials, Git state,
or native permissions are changed. Install and uninstall default to a dry run.
The Hub's tracked projection has its own read-only bootstrap check. Use a trusted
target and avoid editing its installation files while applying. Interrupted applies
resume under the installation lock. A process killed before journal publication may
leave a hidden staging file that Codex will not discover as a skill.
SPDX-License-Identifier: MIT.
"""
import argparse
from contextlib import ExitStack, contextmanager
import fcntl
import json
import os
import pathlib
import re
import stat
import sys
from uuid import uuid4

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from engineering_os import master_docs
from scripts import gaie_bootstrap

ROOT = gaie_bootstrap.ROOT
ENGINE = gaie_bootstrap.ENGINE_DIR
NATIVE_AGENTS = ("gaie-specialist.toml", "gaie-verifier.toml")
MANIFEST = "gaie-codex-install.json"
JOURNAL = "gaie-codex-apply.json"
LIMIT = 1024 * 1024
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
TEMP_NAME = re.compile(r"\.gaie-[a-f0-9]{32}\.tmp")
PROTECTED_AUDIT = (
    "Use the governed master-audit result or a host with independently enforced "
    "read-only tools and approved path scope. Stop and report the blocker if "
    "that boundary is unavailable. Do not run tests, write files or memory, "
    "or issue a checkpoint during an audit. Codex skill metadata grants no permissions."
)


def _source(relative):
    if not isinstance(relative, str) or relative.startswith("/") or any(
        part in {"", ".", ".."} or "\\" in part for part in relative.split("/")
    ):
        raise ValueError("unsafe source path")
    state, detail, content = master_docs._read(ROOT, relative, LIMIT)
    if state != "present":
        raise ValueError(f"source refused: {detail}")
    return content


def _skill(name, source, documents):
    parts = source.decode("utf-8").split("\n---\n", 1)
    if len(parts) != 2 or not parts[0].startswith("---\n"):
        raise ValueError(f"missing skill metadata for {name}")
    metadata = parts[0].splitlines()[1:]
    declared_names = [line[6:].strip() for line in metadata if line.startswith("name: ")]
    descriptions = [line[13:].strip() for line in metadata if line.startswith("description: ")]
    if declared_names != [name] or len(descriptions) != 1 or not descriptions[0]:
        raise ValueError(f"invalid skill metadata for {name}")

    engine = "../gaie-master-router/engine/"
    instructions = [
        "Resolve the paths below against the installed skill directory from discovery.",
        f"For shared instructions run `python3 -B <reader> {name} {gaie_bootstrap.sha(source)}`.",
        f"The reader is `{engine}gaie_codex_reference.py`.",
        "Use its verified output and stop if verification fails. Its Claude-specific",
        "agent, plugin and directory conventions describe the other host.",
        "A route is an offline plan. Verify project and host grants before any execution.",
    ]
    if name == "gaie-audit":
        instructions += ["", PROTECTED_AUDIT]
    else:
        instructions += [
            "",
            "For routing use `python3 -B <router> -- <owner-command>`, passing the exact",
            f"owner command as one argument. The router path is `{engine}gaie_codex_route.py`.",
        ]
    if name in {"gaie-build", "gaie-upgrade", "gaie-cinematic"}:
        document = "MASTER_BUILD" if name == "gaie-build" else "MASTER_UPGRADE"
        instructions += [
            "",
            f"Read the pinned MASTER document with `python3 -B <loader> show {document}`.",
            f"The loader is `{engine}master_docs.py`. Stop if it reports drift.",
            f"The canonical document version is `{documents[document]['version']}`.",
            "For team policy use `agent_team.py` beside the loader. Assign",
            "roles under the actual Codex concurrency and independent review limits.",
        ]
    if name in {"gaie-build", "gaie-upgrade", "gaie-cinematic"}:
        instructions += [
            "",
            f"Read the central policy at `{engine}motion-purpose.json`. Use only reviewed",
            "motions whose purpose and runtime evidence meet that policy.",
        ]
    header = "---\nname: " + name + "\ndescription: " + json.dumps(descriptions[0], ensure_ascii=False) + "\n---\n"
    return (header + "\n".join(instructions) + "\n").encode("utf-8")


def plan():
    """Return the planned bytes, keyed by paths relative to .agents."""
    master = master_docs.verify(ROOT)
    if not master["ok"]:
        raise ValueError("canonical MASTER prompt verification failed")
    manifest = master_docs.load_manifest(ROOT)
    documents = manifest["documents"]
    files = {}
    for relative, source in gaie_bootstrap.plan().items():
        if relative.startswith("agents/"):
            continue  # Codex roles come from the shared registry, not Claude's agent frontmatter.
        content = _source(source)
        if relative.endswith("/SKILL.md"):
            name = pathlib.PurePosixPath(relative).parent.name
            files[relative] = _skill(name, content, documents)
            files[relative.replace("/SKILL.md", "/REFERENCE.md")] = content
        else:
            files[relative] = content
    files[ENGINE + "master_docs.py"] = _source(manifest["implementation"])
    files[ENGINE + "gaie_codex_reference.py"] = _source("scripts/gaie_codex_reference.py")
    files[ENGINE + "gaie_codex_route.py"] = _source("scripts/gaie_codex_route.py")
    files[ENGINE + "master-prompts.json"] = _source(master["manifest"])
    files[ENGINE + "motion-purpose.json"] = _source("governance/policies/motion-purpose.json")
    for record in documents.values():
        files[record["installed_as"]["claude"]] = _source(record["path"])
    return files


def native_agents_plan():
    return {name: _source(f".codex/agents/{name}") for name in NATIVE_AGENTS}


def base(scope, target):
    if scope == "user" and target is None:
        root = pathlib.Path.home()
    elif scope == "project" and target:
        root = pathlib.Path(os.path.abspath(target))
    else:
        raise ValueError("--target is required only for project scope")
    return root / ".agents"


def native_agents_base(scope, target):
    root = base(scope, target).parent
    if scope == "user" and (configured := os.environ.get("CODEX_HOME")):
        codex_home = pathlib.Path(configured)
        if not codex_home.is_absolute() or ".." in codex_home.parts or codex_home == pathlib.Path(codex_home.anchor):
            raise ValueError("CODEX_HOME must be a safe absolute directory")
    else:
        codex_home = root / ".codex"
    return codex_home / "agents"


def _check_directory(descriptor):
    info = os.fstat(descriptor)
    if info.st_uid != os.geteuid() or info.st_mode & 0o022:
        raise ValueError("target and installation directories must be owned and writable only by the operator")


@contextmanager
def _target_at(path):
    descriptor = os.open(path.anchor, DIR_FLAGS)
    try:
        for part in path.parts[1:]:
            child = os.open(part, DIR_FLAGS, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        _check_directory(descriptor)
        if os.path.samestat(os.fstat(descriptor), ROOT.stat()) or all(
            _read_at(descriptor, marker) is not None for marker in (
                "catalog/packs.json", "engineering_os/master_docs.py", "scripts/gaie_codex_bootstrap.py",
            )
        ):
            raise ValueError("Hub projection is tracked; use python3 scripts/gaie_codex_bootstrap.py check")
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def parent_at(root_fd, relative, *, create=False, directory_mode=0o755):
    parts = relative.split("/")
    if any(part in {"", ".", ".."} or "\\" in part for part in parts):
        raise ValueError("unsafe install path")
    descriptor = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            if create:
                try:
                    os.mkdir(part, mode=directory_mode, dir_fd=descriptor)
                    os.fsync(descriptor)
                except FileExistsError:
                    pass
            child = os.open(part, DIR_FLAGS, dir_fd=descriptor)
            try:
                _check_directory(child)
            except (OSError, ValueError):
                os.close(child)
                raise
            os.close(descriptor)
            descriptor = child
        yield descriptor, parts[-1]
    finally:
        os.close(descriptor)


def _file_at(directory, name, *, links=(1,)):
    try:
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None, None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"unsafe file: {name}")
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (not os.path.samestat(info, opened) or opened.st_nlink not in links or opened.st_size > LIMIT
                or opened.st_uid != os.geteuid() or opened.st_mode & 0o022):
            raise ValueError(f"unsafe or oversized file: {name}")
        content = stream.read(LIMIT + 1)
    if len(content) > LIMIT:
        raise ValueError(f"oversized file: {name}")
    return content, opened


def _read_at(root_fd, relative):
    if root_fd is None:
        return None
    try:
        with parent_at(root_fd, relative) as (directory, name):
            return _file_at(directory, name)[0]
    except FileNotFoundError:
        return None


def _stage_at(directory, content):
    temp = f".gaie-{uuid4().hex}.tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            info = os.fstat(stream.fileno())
        os.fsync(directory)
    except BaseException:
        os.unlink(temp, dir_fd=directory)
        raise
    return temp, [info.st_dev, info.st_ino]


def _write_at(root_fd, relative, content, before):
    # Installer metadata is replaced atomically under the .agents lock.
    with parent_at(root_fd, relative) as (directory, name):
        temporary, _ = _stage_at(directory, content)
        try:
            if _file_at(directory, name)[0] != before:
                raise ValueError(f"installer metadata was modified: {relative}")
            os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass


def _read_manifest(raw, desired):
    if raw is None:
        return {}
    data = json.loads(raw, object_pairs_hook=master_docs._pairs)
    if not isinstance(data, dict) or data.keys() != {"schema_version", "files"} or data["schema_version"] != 1:
        raise ValueError("invalid Codex installation manifest")
    files = data["files"]
    if not isinstance(files, dict) or any(path not in desired or not isinstance(digest, str)
                                          or not master_docs.DIGEST.fullmatch(digest)
                                          for path, digest in files.items()):
        raise ValueError("installation manifest contains an unmanaged path or invalid digest")
    return files


def _encoded(data):
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _record_ownership(root_fd, owned, previous):
    if owned:
        data = _encoded({"schema_version": 1, "files": owned})
        if data != previous:
            _write_at(root_fd, MANIFEST, data, previous)
        return data
    if previous is not None:
        if _read_at(root_fd, MANIFEST) != previous:
            raise ValueError("installation manifest was modified")
        os.unlink(MANIFEST, dir_fd=root_fd)
        os.fsync(root_fd)
    return None


def _journal_record(raw, desired, owned):
    record = json.loads(raw, object_pairs_hook=master_docs._pairs)
    required = {"schema_version", "path", "before", "after", "stage", "identity"}
    if (not isinstance(record, dict)
            or record.keys() not in (required, required | {"backup"})
            or type(record["schema_version"]) is not int or record["schema_version"] != 1
            or not isinstance(record["path"], str) or record["path"] not in desired):
        raise ValueError("invalid Codex apply journal")
    before, after = record["before"], record["after"]
    if before == after or any(digest is not None and (
            not isinstance(digest, str) or not master_docs.DIGEST.fullmatch(digest)
    ) for digest in (before, after)):
        raise ValueError("invalid Codex apply journal digests")
    if before is not None and owned.get(record["path"]) not in (before, after):
        raise ValueError("Codex apply journal disagrees with installation ownership")
    stage, identity = record["stage"], record["identity"]
    if after is None:
        if stage is not None or identity is not None:
            raise ValueError("invalid Codex removal journal")
    elif (not isinstance(stage, str) or not TEMP_NAME.fullmatch(stage)
          or not isinstance(identity, list) or len(identity) != 2
          or any(type(value) is not int or value < 0 for value in identity)):
        raise ValueError("invalid Codex staging journal")
    backup = record.get("backup")
    if backup is not None and (before is None or backup == stage or not isinstance(backup, str)
                               or not TEMP_NAME.fullmatch(backup)):
        raise ValueError("invalid Codex backup journal")
    return record


def _is_staged(info, identity):
    return info is not None and [info.st_dev, info.st_ino] == identity


def _reconcile_install(root_fd, path, after, stage, identity):
    try:
        with parent_at(root_fd, path) as (directory, name):
            _, stage_info = _file_at(directory, stage, links=(1, 2))
            if stage_info is not None and not _is_staged(stage_info, identity):
                raise ValueError(f"staged installation file was replaced: {path}")
            content, info = _file_at(directory, name, links=(1, 2))
            same_stage = _is_staged(info, identity)
            linked = any(entry is not None and entry.st_nlink == 2 for entry in (info, stage_info))
            if linked and not (same_stage and stage_info is not None):
                raise ValueError(f"unexpected hard link during installation recovery: {path}")
            if stage_info is not None:
                os.unlink(stage, dir_fd=directory)
                os.fsync(directory)
            return same_stage and gaie_bootstrap.sha(content) == after
    except FileNotFoundError:
        # The operator may have removed the containing directory after interruption.
        return False


def _restore_backup(directory, name, backup, path):
    try:
        os.link(backup, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
    except FileExistsError:
        current = os.stat(name, dir_fd=directory, follow_symlinks=False)
        saved = os.stat(backup, dir_fd=directory, follow_symlinks=False)
        if not os.path.samestat(current, saved):
            raise ValueError(f"file changed during installation; previous bytes preserved at {backup}: {path}") from None
    os.unlink(backup, dir_fd=directory)
    os.fsync(directory)


def _recover_backup(root_fd, path, pending, published):
    backup = pending.get("backup")
    if backup is None:
        return
    with parent_at(root_fd, path) as (directory, name):
        try:
            content, info = _file_at(directory, backup, links=(1, 2))
        except ValueError:
            # A concurrent replacement may be a symlink or another refused file.
            # Preserve it with no overwriting and let normal installation reject it.
            _restore_backup(directory, name, backup, path)
            return
        if info is None:
            return
        valid = gaie_bootstrap.sha(content) == pending["before"]
        if not valid or (pending["after"] is not None and not published):
            _restore_backup(directory, name, backup, path)
        else:
            os.unlink(backup, dir_fd=directory)
            os.fsync(directory)


def _recover(root_fd, desired, owned, previous, *, write):
    raw = _read_at(root_fd, JOURNAL)
    if raw is None:
        return previous
    if not write:
        raise ValueError("Codex installation recovery is pending; rerun install or uninstall with --apply")
    pending = _journal_record(raw, desired, owned)
    path, after, stage, identity = (pending[key] for key in ("path", "after", "stage", "identity"))
    published = after is not None and _reconcile_install(root_fd, path, after, stage, identity)
    _recover_backup(root_fd, path, pending, published)
    if after is None:
        if _read_at(root_fd, path) is None:
            owned.pop(path, None)
    elif published:
        owned[path] = after
    data = _record_ownership(root_fd, owned, previous)
    if _read_at(root_fd, JOURNAL) != raw:
        raise ValueError("Codex apply journal was modified")
    os.unlink(JOURNAL, dir_fd=root_fd)
    os.fsync(root_fd)
    return data


def _apply_change(root_fd, path, before, after):
    with parent_at(root_fd, path, create=after is not None) as (directory, name):
        stage, identity = _stage_at(directory, after) if after is not None else (None, None)
        backup = f".gaie-{uuid4().hex}.tmp" if before is not None else None
        sha = gaie_bootstrap.sha
        journal = _encoded({
            "schema_version": 1,
            "path": path,
            "before": None if before is None else sha(before),
            "after": None if after is None else sha(after),
            "stage": stage,
            "identity": identity,
            "backup": backup,
        })
        try:
            _write_at(root_fd, JOURNAL, journal, None)
        except (OSError, ValueError, KeyboardInterrupt):
            # When publication may have succeeded, leave the stage to recovery.
            try:
                if stage is not None and _read_at(root_fd, JOURNAL) is None:
                    if _is_staged(_file_at(directory, stage)[1], identity):
                        os.unlink(stage, dir_fd=directory)
                        os.fsync(directory)
            except (OSError, ValueError):
                pass
            raise
        if backup is not None:
            os.rename(name, backup, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
            if _file_at(directory, backup)[0] != before:
                _restore_backup(directory, name, backup, path)
                raise ValueError(f"file was modified during installation: {path}")
        if after is not None:
            os.link(stage, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        os.fsync(directory)


def _operation(root_fd, desired, command, write):
    raw = _read_at(root_fd, MANIFEST)
    owned = _read_manifest(raw, desired)
    raw = _recover(root_fd, desired, owned, raw, write=write)
    paths = sorted(owned if command == "uninstall" else desired,
                   key=lambda path: (command == "install" and path.endswith("/SKILL.md"), path))
    actual = {path: _read_at(root_fd, path) for path in paths}
    result = {}
    sha = gaie_bootstrap.sha
    if command == "install":
        conflicts = {
            path for path, present in actual.items()
            if present is not None and present != desired[path] and owned.get(path) != sha(present)
        }
        if conflicts:
            return {
                path: "preserved: unowned or locally modified" if path in conflicts else "blocked: installation conflict"
                for path in paths
            }
    for path, present in actual.items():
        matches = present is not None and owned.get(path) == sha(present)
        if command == "verify":
            result[path] = "missing" if present is None else "current" if present == desired[path] else "outdated" if matches else "modified"
        elif command == "uninstall":
            if present is None:
                result[path] = "already absent"
            elif not matches:
                result[path] = "preserved: locally modified"
                continue
            else:
                result[path] = "removed" if write else "would remove"
                if write:
                    _apply_change(root_fd, path, present, None)
                    raw = _recover(root_fd, desired, owned, raw, write=True)
            if write:
                owned.pop(path, None)
        elif present == desired[path]:
            result[path] = "unchanged"
        else:
            result[path] = ("created" if write else "would create") if present is None else ("updated" if write else "would update")
            if write:
                _apply_change(root_fd, path, present, desired[path])
                raw = _recover(root_fd, desired, owned, raw, write=True)
    if write:
        _record_ownership(root_fd, owned, raw)
    return result


def _apply_installation(target, relative, desired, command, write):
    if command not in {"install", "verify", "uninstall"} or command == "verify" and write:
        raise ValueError("unsupported installation operation")
    installing = write and command == "install"
    with _target_at(target) as target_fd, ExitStack() as stack:
        try:
            parent_fd, name = stack.enter_context(
                parent_at(target_fd, relative, create=installing, directory_mode=0o700)
            )
            if installing:
                try:
                    os.mkdir(name, mode=0o700, dir_fd=parent_fd)
                    os.fsync(parent_fd)
                except FileExistsError:
                    pass
            fd = os.open(name, DIR_FLAGS, dir_fd=parent_fd)
        except FileNotFoundError:
            if installing:
                raise
            return _operation(None, desired, command, False)
        try:
            _check_directory(fd)
            fcntl.flock(fd, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
            return _operation(fd, desired, command, write)
        finally:
            os.close(fd)


def apply(directory, command, write=False):
    """Apply only to one operator-owned .agents directory. Read-only commands leave it absent."""
    directory = pathlib.Path(directory)
    if directory != base("project", directory.parent):
        raise ValueError("install directory must be a canonical .agents directory")
    return _apply_installation(directory.parent, directory.name, plan(), command, write)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("install", "verify", "uninstall"))
    parser.add_argument("--scope", required=True, choices=("project", "user"))
    parser.add_argument("--component", default="skills", choices=("skills", "native-agents"))
    parser.add_argument("--target")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.component == "native-agents":
            directory = native_agents_base(args.scope, args.target)
            relative = directory.relative_to(directory.parent.parent).as_posix()
            files = _apply_installation(directory.parent.parent, relative, native_agents_plan(),
                                        args.command, args.apply)
        else:
            directory = base(args.scope, args.target)
            files = apply(directory, args.command, args.apply)
    except (KeyError, ValueError, OSError) as error:
        print(json.dumps({"status": "error", "error": str(error)}))
        return 1
    good = {"unchanged", "current", "created", "updated", "would create", "would update", "removed",
            "would remove", "already absent"}
    ok = all(state in good for state in files.values())
    print(json.dumps({"command": args.command, "component": args.component, "directory": str(directory),
                      "applied": args.apply, "ok": ok,
                      "files": files, "scope": "installation bytes only; Codex host discovery is measured separately"}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
