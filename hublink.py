"""Unified project registration and link verification for the engineering hub.

Python standard library and git only. A project is linked when its manifest pins an
immutable hub commit and every declared capability file can be reproduced byte for
byte from that commit. A manifest on its own is a declaration, not evidence.
"""

import hashlib
import json
import os
import pathlib
import re
import stat
import subprocess
import tempfile
import types
from contextlib import ExitStack

ROOT = pathlib.Path(__file__).resolve().parent
HUB_URL = "https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub"
MANIFEST = ".engineering/capabilities.json"
MOTION_DIR = ".engineering/vendor/hub-motion"
SKILL_ROOTS = (".claude/skills", ".agents/skills")
SHA = re.compile(r"[a-f0-9]{40}")
DIGEST = re.compile(r"[a-f0-9]{64}")
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
REPOSITORY = re.compile(r"https://github\.com/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+")
CANONICAL_KEYS = ("schema_version", "hub_url", "hub_revision", "project", "capabilities")


def _git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def _no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def load_json_bytes(data):
    try:
        return json.loads(
            data,
            object_pairs_hook=_no_duplicates,
            parse_constant=lambda value: (_ for _ in ()).throw(
                ValueError(f"Invalid JSON number: {value}")
            ),
        )
    except RecursionError:  # deeply nested arrays or objects: one refusal, not a traceback (scan-hardening F3)
        raise ValueError("JSON is nested too deeply") from None


def _write_regular(path, data, label):
    """Write a regular file without following a symlink or blocking on a FIFO swapped in after the plan."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)
                         | getattr(os, "O_CLOEXEC", 0), 0o644)
    with os.fdopen(descriptor, "wb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError(f"{label} is not a regular file; refused without writing it")
        stream.truncate(0)
        stream.write(data)


def _regular_bytes(path, label):
    """The bytes of the regular file at path, or None when nothing is there.

    A FIFO, directory, socket or device is refused without being opened for reading or writing: lstat first,
    then a non-blocking, no-follow open checked with fstat, so a FIFO swapped in afterwards cannot block the
    read either (scan-hardening N6)."""
    try:
        mode = os.lstat(path).st_mode
    except (FileNotFoundError, NotADirectoryError):
        return None
    if stat.S_ISLNK(mode):
        raise ValueError(f"Symlink refused: {label}")
    if not stat.S_ISREG(mode):
        raise ValueError(f"{label} is not a regular file; refused without opening it")
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError(f"{label} is not a regular file; refused without opening it")
        return stream.read()


def head():
    return _git("rev-parse", "HEAD").stdout.decode().strip()


def has_commit(revision):
    if not SHA.fullmatch(revision or ""):
        return False
    return _git("cat-file", "-e", revision + "^{commit}").returncode == 0


def on_main(revision):
    """True or False when main history is available, None when it cannot be proven."""
    for ref in ("refs/remotes/origin/main", "refs/heads/main"):
        if _git("rev-parse", "--verify", "--quiet", ref).returncode:
            continue
        if _git("merge-base", "--is-ancestor", revision, ref).returncode == 0:
            return True
        shallow = _git("rev-parse", "--is-shallow-repository").stdout.strip() == b"true"
        return None if shallow else False
    return None


def reviewed_commit(revision):
    """Only merged main commits are eligible to provide executable capabilities."""
    return has_commit(revision) and on_main(revision) is True


def read(revision, path):
    result = _git("show", f"{revision}:{path}")
    if result.returncode:
        raise ValueError(f"{path} is not in the hub at {revision[:12]}")
    return result.stdout


def tree(revision, prefix):
    listing = _git("ls-tree", "-r", "--name-only", "-z", revision, "--", prefix).stdout
    return [path for path in listing.decode().split("\0") if path]


def _skill_files(revision, name):
    prefix = f"skills/{name}/"
    sources = tree(revision, prefix)
    if prefix + "SKILL.md" not in sources:
        raise ValueError(f"Skill {name} is not in the hub at {revision[:12]}")
    return [
        {"path": f"{root}/{name}/{source[len(prefix):]}", "source": source, "mode": "copy"}
        for source in sources
        for root in SKILL_ROOTS
    ]


def motion_specs(revision):
    """Map motion id to its specification path at a hub revision."""
    specs = {}
    for source in tree(revision, "motion-library/specs/"):
        if source.endswith(".json"):
            specs[load_json_bytes(read(revision, source))["id"]] = source
    return specs


def _compiler(revision):
    module = types.ModuleType("hub_motion_compiler")
    source = read(revision, "motion-library/compiler.py")
    exec(compile(source, "motion-library/compiler.py", "exec"), module.__dict__)
    return module


ENGINE_ROOT = "packages/motion-engines"
ENGINE_DIR = ".engineering/vendor/motion-engines"
ENGINE_MODULES = (
    "quantum", "camera", "hologram", "glass", "neural", "twin", "particles", "lighting", "typography", "micro",
    "dashboard", "transitions", "physics", "shaders", "icons", "product", "networks", "atmosphere", "story", "compositions",
)
_JS_IMPORT = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(\s*|\bimport\s+)(['"])(\.{1,2}/[^'"\n]+)\1""")


def _engine_motion_files(revision, name):
    """One engine-native motion and exactly the local modules it imports, nothing else.

    The files keep their relative layout under ENGINE_DIR, so the imports inside them
    still resolve. Only relative imports inside packages/motion-engines are followed.
    """
    module = next((key for key in ENGINE_MODULES if name.startswith(key + "-")), None)
    if module is None:
        raise ValueError(f"Engine motion {name} has no known module prefix")
    entry = f"{ENGINE_ROOT}/motions/{module}/{name[len(module) + 1:]}.mjs"
    seen, queue = {}, [entry]
    while queue:
        source = queue.pop()
        if source in seen:
            continue
        try:
            text = read(revision, source)
        except ValueError:
            if source == entry:
                raise ValueError(f"Engine motion {name} is not in the hub at {revision[:12]}") from None
            raise
        seen[source] = True
        for _, specifier in _JS_IMPORT.findall(text.decode("utf-8")):
            resolved = pathlib.PurePosixPath(source).parent.joinpath(specifier)
            parts = []
            for part in resolved.parts:
                if part == "..":
                    if not parts:
                        raise ValueError(f"{source} imports outside the repository: {specifier}")
                    parts.pop()
                elif part != ".":
                    parts.append(part)
            target = "/".join(parts)
            if not target.startswith(ENGINE_ROOT + "/") or not target.endswith(".mjs"):
                raise ValueError(f"{source} imports outside the motion package: {specifier}")
            queue.append(target)
    return [
        {"path": f"{ENGINE_DIR}/{source[len(ENGINE_ROOT) + 1:]}", "source": source, "mode": "copy"}
        for source in sorted(seen)
    ]


def resolve(revision, capability_id):
    """Return the project files a capability provides, reproduced from one hub revision."""
    kind, _, name = str(capability_id).partition(":")
    if not NAME.fullmatch(name):
        raise ValueError(f"Invalid capability id: {capability_id}")
    if kind == "skill":
        files = _skill_files(revision, name)
    elif kind == "motion":
        source = motion_specs(revision).get(name)
        if source is None:
            raise ValueError(f"Motion {name} has no specification at {revision[:12]}")
        files = [
            {"path": f"{MOTION_DIR}/{name}.json", "source": source, "mode": "copy"},
            {"path": f"{MOTION_DIR}/{name}.css", "source": source, "mode": "css"},
        ]
    elif kind == "pack":
        pack = load_json_bytes(read(revision, "catalog/packs.json"))["packs"].get(name)
        if pack is None:
            raise ValueError(f"Pack {name} is not in the hub at {revision[:12]}")
        files = [row for skill in pack.get("skills", []) for row in _skill_files(revision, skill)]
        files += [
            {"path": path, "source": source, "mode": "copy"}
            for source, path in sorted(pack.get("files", {}).items())
        ]
    elif kind == "engine-motion":
        files = _engine_motion_files(revision, name)
    else:
        raise ValueError(f"Unknown capability kind: {capability_id}")
    compiler = None
    for row in files:
        data = read(revision, row["source"])
        if row["mode"] == "css":
            compiler = compiler or _compiler(revision)
            data = compiler.compile_css(load_json_bytes(data)).encode("utf-8")
        row["data"] = data
    return files


def _destination(target, relative):
    parts = pathlib.PurePosixPath(relative).parts
    if not parts or relative.startswith("/") or ".." in parts or parts[0] == ".git":
        raise ValueError(f"Unsafe project path: {relative}")
    current = target
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"Symlink refused: {relative}")
    return current


def validate_manifest(manifest):
    """Return a list of problems; an empty list means the manifest is well formed."""
    if not isinstance(manifest, dict):
        return ["manifest must be a JSON object"]
    errors = []
    if manifest.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    if not SHA.fullmatch(str(manifest.get("hub_revision") or "")):
        errors.append("hub_revision must be a full commit SHA")
    if manifest.get("hub_url", HUB_URL) != HUB_URL:
        errors.append("hub_url must be the shared hub")
    budget = manifest.get("budget_additional_sar")
    if isinstance(budget, bool) or budget != 0:
        errors.append("budget_additional_sar must be 0 without explicit approval")
    if manifest.get("production_runtime_dependency", False) is not False:
        errors.append("production_runtime_dependency must be false")
    project = manifest.get("project", {})
    if not isinstance(project, dict):
        errors.append("project must be an object")
    else:
        if "id" in project and not NAME.fullmatch(str(project["id"])):
            errors.append("project.id must be a lowercase slug")
        if "repository" in project and not REPOSITORY.fullmatch(str(project["repository"])):
            errors.append("project.repository must be a GitHub repository URL")
    capabilities = manifest.get("capabilities")
    if not isinstance(capabilities, list):
        return errors + ["capabilities must be a list"]
    seen = set()
    for capability in capabilities:
        if not isinstance(capability, dict) or not isinstance(capability.get("id"), str):
            errors.append("each capability needs an id")
            continue
        kind, separator, name = capability["id"].partition(":")
        if separator != ":" or kind not in {"skill", "motion", "pack", "engine-motion"} or not NAME.fullmatch(name):
            errors.append(f"invalid capability id {capability['id']}")
        if capability["id"] in seen:
            errors.append(f"duplicate capability {capability['id']}")
        seen.add(capability["id"])
        files = capability.get("files")
        if not isinstance(files, list) or not files:
            errors.append(f"{capability['id']} needs a file list")
            continue
        # Only string paths are compared: an unhashable path (a list or an object) is reported below as an
        # invalid file entry instead of raising TypeError (review-wave2-install F3).
        paths = [row["path"] for row in files if isinstance(row, dict) and isinstance(row.get("path"), str)]
        if len(paths) != len(set(paths)):
            errors.append(f"{capability['id']} has duplicate file paths")
        for row in files:
            valid = (
                isinstance(row, dict)
                and isinstance(row.get("path"), str)
                and isinstance(row.get("source"), str)
                and row.get("mode") in ("copy", "css")
                and DIGEST.fullmatch(str(row.get("sha256")))
            )
            if not valid:
                errors.append(f"{capability['id']} has an invalid file entry")
    return errors


def load_manifest(target):
    path = pathlib.Path(target) / MANIFEST
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Symlink refused")
    data = _regular_bytes(path, MANIFEST)
    return None if data is None else load_json_bytes(data)


def validate_existing_claims(manifest):
    """Refuse to trust managed/deletable paths until the old pin reproduces them."""
    capabilities = manifest.get("capabilities", [])
    if not capabilities:
        return
    revision = manifest["hub_revision"]
    if not reviewed_commit(revision):
        raise ValueError("Existing capability pin is not a reviewed main commit")
    for capability in capabilities:
        expected = []
        for row in resolve(revision, capability["id"]):
            expected.append(
                {
                    "path": row["path"],
                    "source": row["source"],
                    "mode": row["mode"],
                    "sha256": sha256(row["data"]),
                }
            )
        actual = sorted(capability["files"], key=lambda row: row["path"])
        if actual != sorted(expected, key=lambda row: row["path"]):
            raise ValueError(
                f"Existing manifest claim for {capability['id']} does not match its pinned source"
            )


def _make_parents(directory, created):
    missing = []
    while not directory.exists():
        missing.append(directory)
        directory = directory.parent
    for path in reversed(missing):
        try:
            path.mkdir()
        except FileExistsError:
            if path.is_symlink() or not path.is_dir():
                raise
        else:
            created.append(path)


def _prune_empty(paths):
    for path in paths:
        try:
            path.rmdir()
        except OSError:
            # Nonempty or concurrently removed directories need no cleanup.
            pass


def _file_stamp(path):
    info = path.stat(follow_symlinks=False)
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns


def _apply_registration(target, manifest_path, old_manifest, new_manifest, changes, unchanged):
    """Stage all writes, serialize Hub writers, and roll back ordinary apply failures."""
    created = []
    completed = []
    deleted_parents = []
    sentinel = manifest_path.with_suffix(".json.tmp")
    sentinel_identity = None
    committed = False
    try:
        _make_parents(manifest_path.parent, created)
        try:
            stream = sentinel.open("xb")
        except FileExistsError:
            raise ValueError("Temporary manifest path already exists") from None
        with stream:
            identity = os.fstat(stream.fileno())
            sentinel_identity = identity.st_dev, identity.st_ino
            stream.write(new_manifest)
        if _regular_bytes(manifest_path, MANIFEST) != old_manifest:
            raise ValueError("Manifest changed during registration; retry")

        with ExitStack() as scratch:
            staged = []
            for relative, previous, data in changes:
                destination = _destination(target, relative)
                if _regular_bytes(destination, relative) != previous:
                    raise ValueError(f"Changed during registration: {relative}; retry")
                mode = stat.S_IMODE(destination.stat().st_mode) if previous is not None else None
                _make_parents(destination.parent, created)
                directory = pathlib.Path(scratch.enter_context(
                    tempfile.TemporaryDirectory(prefix=".gaie-register-", dir=destination.parent)
                ))
                backup = None
                replacement = None
                if previous is not None:
                    backup = directory / "before"
                    _write_regular(backup, previous, relative)
                    backup.chmod(mode)
                if data is not None:
                    replacement = directory / "after"
                    _write_regular(replacement, data, relative)
                    if mode is not None:
                        replacement.chmod(mode)
                staged.append((relative, previous, data, backup, replacement))

            try:
                for relative, previous, data, backup, replacement in staged:
                    destination = _destination(target, relative)
                    if _regular_bytes(destination, relative) != previous:
                        raise ValueError(f"Changed during registration: {relative}; retry")
                    if replacement is None:
                        destination.unlink()
                        stamp = None
                        deleted_parents.extend(
                            parent for parent in list(destination.parents)[:2] if parent != target
                        )
                    else:
                        stamp = _file_stamp(replacement)
                        replacement.replace(destination)
                    completed.append((relative, backup, stamp, data))
                expected_files = unchanged + [(relative, data) for relative, _, _, data in completed]
                for relative, expected in expected_files:
                    destination = _destination(target, relative)
                    if _regular_bytes(destination, relative) != expected:
                        raise ValueError(f"Changed during registration: {relative}; retry")
                if _regular_bytes(manifest_path, MANIFEST) != old_manifest:
                    raise ValueError("Manifest changed during registration; retry")
                if old_manifest != new_manifest:
                    if (_file_stamp(sentinel)[:2] != sentinel_identity
                            or _regular_bytes(sentinel, MANIFEST) != new_manifest):
                        raise ValueError("Temporary manifest changed during registration; retry")
                    sentinel.replace(manifest_path)
                    sentinel_identity = None
                committed = True
            except (Exception, KeyboardInterrupt) as failure:
                conflicts = []
                for relative, backup, stamp, data in reversed(completed):
                    try:
                        destination = _destination(target, relative)
                        if _regular_bytes(destination, relative) != data:
                            raise ValueError("file changed")
                        if stamp is not None and _file_stamp(destination) != stamp:
                            raise ValueError("file changed")
                        if backup is None:
                            destination.unlink()
                        else:
                            backup.replace(destination)
                    except (OSError, ValueError):
                        conflicts.append(relative)
                if conflicts:
                    raise ValueError("Registration rollback could not restore: " + ", ".join(conflicts)) from failure
                raise
    finally:
        if sentinel_identity is not None:
            try:
                if _file_stamp(sentinel)[:2] == sentinel_identity:
                    sentinel.unlink()
            except FileNotFoundError:
                pass
        if committed:
            _prune_empty(dict.fromkeys(deleted_parents))
        else:
            _prune_empty(reversed(created))


def register(
    target,
    revision,
    project_id=None,
    repository=None,
    capabilities=(),
    apply=False,
    remove=(),
):
    """Install capabilities from one hub revision and record them in the manifest.

    Dry-run unless apply is set. Capabilities already declared are reinstalled from the
    new revision, so the same command re-pins a project. A project file the hub does not
    manage is never overwritten: identical content is adopted, different content stops.
    Removing a capability deletes only files that still match their recorded checksum.
    Applying a plan stages files and rolls them back on ordinary write failures.
    """
    if not reviewed_commit(revision):
        raise ValueError("A reviewed commit on the hub main branch is required")
    target = pathlib.Path(target).resolve()
    if not target.is_dir():
        raise ValueError("Existing directory required")
    manifest_path = _destination(target, MANIFEST)
    current = _regular_bytes(manifest_path, MANIFEST)
    old = {}
    if current is not None:
        old = load_json_bytes(current)
        problems = validate_manifest(old)
        if problems:
            raise ValueError("Existing manifest is invalid: " + "; ".join(problems))
        validate_existing_claims(old)
    managed = {row["path"] for item in old.get("capabilities", []) for row in item["files"]}
    wanted = list(dict.fromkeys([item["id"] for item in old.get("capabilities", [])] + list(capabilities)))
    removing = set(remove)
    if removing - set(wanted):
        raise ValueError("Cannot remove what is not registered: " + ", ".join(sorted(removing - set(wanted))))
    wanted = [capability_id for capability_id in wanted if capability_id not in removing]
    plan, contents, originals, entries = {}, {}, {}, []
    for capability_id in wanted:
        rows = []
        for row in resolve(revision, capability_id):
            destination = _destination(target, row["path"])
            digest = sha256(row["data"])
            if contents.setdefault(row["path"], row["data"]) != row["data"]:
                raise ValueError(f"Two capabilities provide different content for {row['path']}")
            existing = _regular_bytes(destination, row["path"])
            originals[row["path"]] = existing
            if existing is None:
                plan[row["path"]] = "create"
            elif sha256(existing) == digest:
                plan[row["path"]] = "unchanged"
            else:
                plan[row["path"]] = "update" if row["path"] in managed else "conflict"
            rows.append({"path": row["path"], "source": row["source"], "mode": row["mode"], "sha256": digest})
        entries.append({"id": capability_id, "files": rows})
    conflicts = sorted(path for path, state in plan.items() if state == "conflict")
    if conflicts:
        raise ValueError("Refusing to overwrite project files the hub does not manage: " + ", ".join(conflicts))
    for item in old.get("capabilities", []):
        for row in item["files"] if item["id"] in removing else []:
            if row["path"] in plan:
                continue
            destination = _destination(target, row["path"])
            try:
                existing = _regular_bytes(destination, row["path"])
            except ValueError:
                plan[row["path"]] = "kept: not a regular file"
                continue
            if existing is None:
                plan[row["path"]] = "already absent"
            elif sha256(existing) == row["sha256"]:
                plan[row["path"]] = "delete"
                originals[row["path"]] = existing
            else:
                plan[row["path"]] = "kept: edited in the project"
    project = dict(old.get("project") or {})
    if project_id:
        project["id"] = project_id
    if repository:
        project["repository"] = repository
    manifest = {"schema_version": 1, "hub_url": HUB_URL, "hub_revision": revision}
    if project:
        manifest["project"] = project
    manifest["capabilities"] = entries
    manifest.update({key: value for key, value in old.items() if key not in CANONICAL_KEYS})
    manifest.update(budget_additional_sar=0, production_runtime_dependency=False)
    problems = validate_manifest(manifest)
    if problems:
        raise ValueError("; ".join(problems))
    text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    stale = sorted(managed - set(plan))
    encoded_manifest = text.encode("utf-8")
    plan[MANIFEST] = "unchanged" if current == encoded_manifest else ("update" if current is not None else "create")
    if apply:
        changes = [
            (path, originals[path], contents.get(path))
            for path, state in plan.items()
            if path != MANIFEST and state in {"create", "update", "delete"}
        ]
        unchanged = [(path, data) for path, data in contents.items() if plan[path] == "unchanged"]
        if changes or unchanged or current != encoded_manifest:
            _apply_registration(target, manifest_path, current, encoded_manifest, changes, unchanged)
    return {
        "applied": bool(apply),
        "hub_revision": revision,
        "capabilities": wanted,
        "files": plan,
        "no_longer_provided": stale,
    }


def verify(target, strict=False):
    """Check a project's link against the pinned hub revision.

    Normal mode fails on any integrity problem. Strict mode also requires at least one
    verified capability and a pin that is proven to be on the hub's main history.
    """
    target = pathlib.Path(target).resolve()
    checks, warnings = [], []
    report = {"ok": False, "level": "broken", "strict": bool(strict), "project": None, "hub_revision": None,
              "pin_on_main": None, "verified_files": 0, "checks": checks, "warnings": warnings}

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        return bool(ok)

    try:
        manifest = load_manifest(target)
    except ValueError as error:
        check("manifest-readable", False, str(error))
        return report
    if not check("manifest-present", manifest is not None, MANIFEST):
        return report
    problems = validate_manifest(manifest)
    if not check("manifest-schema", not problems, "; ".join(problems)):
        return report
    revision = manifest["hub_revision"]
    report.update(project=manifest.get("project"), hub_revision=revision)
    if not check("pinned-revision-in-hub", has_commit(revision), revision):
        return report
    reviewed = report["pin_on_main"] = on_main(revision)
    if not check(
        "pinned-revision-on-main",
        reviewed is True,
        "" if reviewed is True else ("main history unavailable" if reviewed is None else "revision is not on main"),
    ):
        return report
    declared, verified = set(), 0
    for capability in manifest["capabilities"]:
        name = "capability " + capability["id"]
        try:
            expected = {row["path"]: row for row in resolve(revision, capability["id"])}
        except ValueError as error:
            check(name, False, str(error))
            continue
        listed = {row["path"] for row in capability["files"]}
        declared |= listed
        bad = sorted(set(expected) ^ listed)
        for row in capability["files"]:
            wanted = expected.get(row["path"])
            if wanted is None:
                continue
            try:
                destination = _destination(target, row["path"])
            except ValueError:
                bad.append(row["path"])
                continue
            actual = sha256(destination.read_bytes()) if destination.is_file() else None
            wanted_digest = sha256(wanted["data"])
            metadata_matches = (
                row.get("source") == wanted["source"]
                and row.get("mode") == wanted["mode"]
                and row.get("sha256") == wanted_digest
            )
            if metadata_matches and actual == wanted_digest:
                verified += 1
            else:
                bad.append(row["path"])
        detail = f"{len(listed) - len(set(bad) & listed)}/{len(listed)} files match the hub at the pin"
        check(name, not bad, detail + ("; mismatch: " + ", ".join(sorted(set(bad))) if bad else ""))
    undeclared = []
    for source in tree(revision, "skills/"):
        if source.endswith("/SKILL.md"):
            for root in SKILL_ROOTS:
                relative = f"{root}/{source.split('/')[1]}/SKILL.md"
                path = target / relative
                if relative not in declared and path.is_file():
                    same = sha256(path.read_bytes()) == sha256(read(revision, source))
                    undeclared.append(f"{relative} ({'identical to' if same else 'differs from'} the hub)")
    if undeclared:
        warnings.append("hub skills present but not declared in the manifest: " + ", ".join(undeclared))
    if not manifest["capabilities"]:
        warnings.append("no capability is declared: this manifest is a declaration, not evidence of a working link")
    intact = all(row["ok"] for row in checks)
    linked = intact and verified > 0
    report.update(
        verified_files=verified,
        level="verified" if linked else ("declared-only" if intact else "broken"),
        ok=intact and (not strict or (linked and reviewed is True)),
    )
    return report


def projects():
    """Validated public project registry. Private repositories are never listed here."""
    rows = load_json_bytes((ROOT / "projects/registry.json").read_bytes())["projects"]
    return validate_projects(rows)


def validate_projects(rows):
    ids = [row.get("id") for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate project IDs")
    for row in rows:
        if not NAME.fullmatch(str(row.get("id") or "")):
            raise ValueError("Invalid project ID")
        if not REPOSITORY.fullmatch(str(row.get("repository") or "")):
            raise ValueError("Invalid project repository")
        if row.get("visibility") != "public":
            raise ValueError("Only public repositories may be listed in the public registry")
        if row.get("manifest") != MANIFEST or not NAME.fullmatch(str(row.get("default_branch") or "")):
            raise ValueError("Invalid project entry")
    return rows


def audit_projects():
    """Clone each registered public project and verify its link. Network access required."""
    results = []
    for row in projects():
        with tempfile.TemporaryDirectory() as workdir:
            clone = subprocess.run(
                ["git", "clone", "--quiet", "--depth", "1", "--branch", row["default_branch"],
                 row["repository"], workdir + "/project"],
                capture_output=True,
            )
            if clone.returncode:
                results.append({"id": row["id"], "ok": False, "level": "unreachable", "verified_files": 0})
                continue
            report = verify(workdir + "/project", strict=True)
            results.append({key: report[key] for key in ("ok", "level", "hub_revision", "pin_on_main", "verified_files")}
                           | {"id": row["id"], "warnings": report["warnings"]})
    return results
