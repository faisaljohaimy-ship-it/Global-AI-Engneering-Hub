"""Bounded local package-manifest preflight against reviewed OpenAI Codex conventions."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys


SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
COMPAT = (".codex-plugin", "plugin.json")
BASE_STRINGS = ("version", "description", "homepage", "repository", "license")
PORTABLE_FIELDS = {"$schema", "name", "author", "keywords", "extensions", *BASE_STRINGS}
MAX_BYTES = 256 * 1024


class InvalidManifest(ValueError):
    def __init__(self, field: str, reason: str):
        super().__init__(reason)
        self.field = field
        self.reason = reason


def unique_items(items: list[tuple[str, object]]) -> dict:
    value = {}
    for key, item in items:
        if key in value:
            raise ValueError("duplicate JSON field")
        value[key] = item
    return value


def reject_constant(_value: str) -> None:
    raise ValueError("non-finite JSON number")


def local_path(root: Path, pieces: tuple[str, ...], field: str, expected: str) -> Path:
    current = root
    for piece in pieces:
        current = current / piece
        if current.is_symlink():
            raise InvalidManifest(field, "symlinks are outside this local preflight")
    try:
        file_mode = current.stat().st_mode
    except OSError:
        raise InvalidManifest(field, "referenced resource is missing or inaccessible") from None
    regular = stat.S_ISREG(file_mode)
    directory = stat.S_ISDIR(file_mode)
    if not {"file": regular, "directory": directory, "path": regular or directory}[expected]:
        raise InvalidManifest(field, f"expected a regular {expected}")
    return current


def manifest_json(root: Path, pieces: tuple[str, ...]) -> dict:
    field = "/".join(pieces)
    path = local_path(root, pieces, field, "file")
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path, flags), "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise InvalidManifest(field, "expected a regular manifest")
            content = handle.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise InvalidManifest(field, "manifest exceeds the local size limit")
        result = json.loads(content.decode("utf-8"), object_pairs_hook=unique_items, parse_constant=reject_constant)
    except InvalidManifest:
        raise
    except (OSError, UnicodeError, ValueError, RecursionError):
        raise InvalidManifest(field, "malformed or unreadable JSON") from None
    if not isinstance(result, dict):
        raise InvalidManifest(field, "manifest must be a JSON object")
    return result


def check_identity(manifest: dict, portable: bool) -> None:
    name = manifest.get("name")
    if (not isinstance(name, str) or len(name) > 64 or ".." in name or "--" in name
            or not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", name)):
        raise InvalidManifest("name", "expected a portable lowercase plugin identifier")
    if portable and manifest.get("$schema") != SCHEMA:
        raise InvalidManifest("$schema", "this preflight covers only Agent Plugins 1.0.0")
    if portable and manifest.keys() - PORTABLE_FIELDS:
        raise InvalidManifest("plugin.json", "unexpected portable top-level field")
    for key in BASE_STRINGS:
        if key in manifest and not isinstance(manifest[key], str):
            raise InvalidManifest(key, "expected a string")
    if "keywords" in manifest and (not isinstance(manifest["keywords"], list)
                                  or not all(isinstance(word, str) for word in manifest["keywords"])):
        raise InvalidManifest("keywords", "expected an array of strings")
    if "author" in manifest:
        author = manifest["author"]
        if not isinstance(author, dict) or not all(isinstance(x, str) for x in author.values()):
            raise InvalidManifest("author", "expected an object of string values")
        if portable and author.keys() - {"name", "email", "url"}:
            raise InvalidManifest("author", "unexpected portable author field")


def check_paths(root: Path, manifest: dict, *, portable: bool, inspect_hooks: bool) -> int:
    references: list[tuple[str, str, str]] = []

    def add(field: str, value: object, expected: str) -> None:
        if not isinstance(value, str):
            raise InvalidManifest(field, "expected a string path")
        references.append((field, value, expected))

    def add_paths(field: str, value: object, expected: str) -> None:
        if isinstance(value, list):
            for pos, entry in enumerate(value):
                add(f"{field}[{pos}]", entry, expected)
        else:
            add(field, value, expected)

    if not portable:
        for key, expected in (("skills", "directory"), ("commands", "path")):
            if key in manifest:
                add_paths(key, manifest[key], expected)
    for key in ("apps", "onboardingSkill"):
        if key in manifest:
            add(key, manifest[key], "file")
    if not portable and "mcpServers" in manifest and not isinstance(manifest["mcpServers"], dict):
        add("mcpServers", manifest["mcpServers"], "file")
    if inspect_hooks and "hooks" in manifest:
        hooks = manifest["hooks"]
        if not isinstance(hooks, dict) and not (
            isinstance(hooks, list) and all(isinstance(value, dict) for value in hooks)
        ):
            add_paths("hooks", hooks, "file")
    if "interface" in manifest:
        interface = manifest["interface"]
        if not isinstance(interface, dict):
            raise InvalidManifest("interface", "expected an object")
        for key in ("logo", "logoDark", "composerIcon"):
            if key in interface:
                add(f"interface.{key}", interface[key], "file")
        if "screenshots" in interface:
            if not isinstance(interface["screenshots"], list):
                raise InvalidManifest("interface.screenshots", "expected an array of paths")
            add_paths("interface.screenshots", interface["screenshots"], "file")
    for field, value, expected in references:
        pieces = tuple(value[2:].rstrip("/").split("/"))
        if (not value.startswith("./") or any(piece in {"", ".", ".."} for piece in pieces)
                or "\\" in value or ":" in value or any(ord(char) < 32 for char in value)):
            raise InvalidManifest(field, "expected a package-relative ./ path with ordinary components")
        if field == "onboardingSkill" and pieces[-1] != "SKILL.md":
            raise InvalidManifest(field, "expected a packaged SKILL.md")
        local_path(root, pieces, field, expected)
    return len(references)


def inspect_plugin(path: Path) -> dict:
    cwd = Path.cwd().resolve()
    if ".." in path.parts:
        raise InvalidManifest("package", "select a package under the current directory")
    requested = path if path.is_absolute() else cwd / path
    if not requested.is_relative_to(cwd):
        raise InvalidManifest("package", "select a package under the current directory")
    root = local_path(cwd, requested.relative_to(cwd).parts, "package", "directory")
    portable_file = root / "plugin.json"
    fallback = root.joinpath(*COMPAT)
    if portable_file.exists() or portable_file.is_symlink():
        manifest = manifest_json(root, ("plugin.json",))
        check_identity(manifest, portable=True)
        extensions = manifest.get("extensions", {})
        if not isinstance(extensions, dict) or not all(isinstance(value, dict) for value in extensions.values()):
            raise InvalidManifest("extensions", "expected an object of extension objects")
        checked = 0
        for fixed, expected in (("skills", "directory"), ("mcp.json", "file")):
            item = root / fixed
            if item.exists() or item.is_symlink():
                local_path(root, (fixed,), fixed, expected)
                checked += 1
        if "com.openai" in extensions:
            checked += check_paths(root, extensions["com.openai"], portable=True, inspect_hooks=True)
            settings = "inline"
        elif fallback.exists() or fallback.is_symlink():
            # Codex reads fallback presentation/apps, while hooks need a root overlay opt-in.
            checked += check_paths(root, manifest_json(root, COMPAT), portable=True, inspect_hooks=False)
            settings = "compatibility-fallback"
        else:
            settings = "none"
        return {"status": "passed", "layout": "agent-plugins-1.0.0", "openai_settings": settings, "checked_paths": checked}
    manifest = manifest_json(root, COMPAT)
    check_identity(manifest, portable=False)
    checked = check_paths(root, manifest, portable=False, inspect_hooks=True)
    return {"status": "passed", "layout": "codex-compatibility", "openai_settings": "legacy", "checked_paths": checked}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    args = parser.parse_args()
    try:
        evidence = inspect_plugin(args.package)
    except InvalidManifest as error:
        print(json.dumps({"status": "failed", "field": error.field, "reason": error.reason}))
        return 1
    print(json.dumps(evidence, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
