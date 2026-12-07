"""Search authorized local UTF-8 snapshots and cite exact source lines.

SPDX-License-Identifier: MIT
"""
import argparse
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import PurePosixPath
import re
import stat
import sys
import unicodedata


MAX_FILES = 64
MAX_DIRECTORY_ENTRIES = 128
MAX_FILE_BYTES = 256 * 1024
MAX_CORPUS_BYTES = 1024 * 1024
MAX_QUERY_BYTES = 256
MAX_QUOTE_BYTES = 384
MAX_TERMS = 8
MAX_HITS = 12

SKILL_SCOPE = ".agents/skills"
AGENT_SCOPE = ".codex/agents"
MARKETPLACE = ".agents/plugins/marketplace.json"
DEFINITION_SCOPES = (SKILL_SCOPE, AGENT_SCOPE, MARKETPLACE)
PUBLIC_MANIFESTS = frozenset({"catalog/registry.json", "governance/policies/skill-fabric.json"})
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,79}\Z")
WORD = re.compile(r"[^\W_]+")
ARABIC_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ـ": None})
CREDENTIAL = re.compile(
    r"""(?im)-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\b(?:sk-ant-|sk-proj-|gh[opusr]_|github_pat_|"""
    r"""xox[baprs]-|AKIA)[A-Za-z0-9_-]{14,}|\bbearer\s+[A-Za-z0-9_./=-]{12,}|"""
    r"""^\s*["']?(?:password|api[_-]?key|client[_-]?secret|access[_-]?token)["']?\s*[:=]\s*\S+"""
)
SENSITIVE_STEMS = frozenset({
    "auth", "credential", "credentials", "environment", "env", "key", "keys", "private-key",
    "private-keys", "secret", "secrets", "settings", "token", "tokens",
})


class Refused(ValueError):
    """An invalid input or inaccessible scope."""


def terms(text):
    folded = unicodedata.normalize("NFKC", text).translate(ARABIC_FOLD).casefold()
    return set(WORD.findall("".join(char for char in folded if unicodedata.category(char) != "Mn")))


def components(path, *, absolute):
    if not path or len(path) > 600 or "\\" in path or any(ord(char) < 32 or ord(char) == 127 for char in path):
        raise Refused("invalid path")
    if path.startswith("/") != absolute:
        raise Refused("root must be absolute and sources must be relative")
    parts = (path[1:] if absolute else path).split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise Refused("non-canonical path refused")
    return parts


def sensitive_name(part):
    return PurePosixPath(part).stem.casefold() in SENSITIVE_STEMS or bool(CREDENTIAL.search(part))


def source_components(path):
    if CREDENTIAL.search(path):
        raise Refused("credential-shaped path refused")
    parts = components(path, absolute=False)
    definition = (
        path == MARKETPLACE
        or (len(parts) == 4 and parts[:2] == [".agents", "skills"] and SLUG.fullmatch(parts[2])
            and parts[3] == "SKILL.md")
        or (len(parts) == 3 and parts[:2] == [".codex", "agents"] and parts[2].endswith(".toml")
            and SLUG.fullmatch(parts[2][:-5]))
    )
    if not definition:
        if any(part.startswith(".") or sensitive_name(part) for part in parts):
            raise Refused("sensitive or hidden path refused")
        if path not in PUBLIC_MANIFESTS and PurePosixPath(path).suffix.lower() not in {".txt", ".md"}:
            raise Refused("source type is not an approved snapshot or definition")
    elif any(sensitive_name(part) for part in parts[2:]):
        raise Refused("sensitive definition name refused")
    return parts


@contextmanager
def directory(parts, *, parent=None):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    with ExitStack() as stack:
        if parent is None:
            parent = os.open("/", flags)
            stack.callback(os.close, parent)
        for part in parts:
            parent = os.open(part, flags, dir_fd=parent)
            stack.callback(os.close, parent)
        yield parent


def definitions(root_fd, scope):
    if scope == MARKETPLACE:
        with directory([".agents", "plugins"], parent=root_fd) as folder:
            if not stat.S_ISREG(os.stat("marketplace.json", dir_fd=folder, follow_symlinks=False).st_mode):
                raise Refused("definition file must be regular and unlinked")
        return [MARKETPLACE]
    paths = []
    with directory(scope.split("/"), parent=root_fd) as folder, os.scandir(folder) as entries:
        for count, entry in enumerate(entries, 1):
            if count > MAX_DIRECTORY_ENTRIES:
                raise Refused("definition directory exceeds entry limit")
            if sensitive_name(entry.name):
                continue
            if scope == SKILL_SCOPE and SLUG.fullmatch(entry.name) and entry.is_dir(follow_symlinks=False):
                with directory([entry.name], parent=folder) as child:
                    try:
                        info = os.stat("SKILL.md", dir_fd=child, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if stat.S_ISREG(info.st_mode):
                        paths.append(f"{scope}/{entry.name}/SKILL.md")
            if scope == AGENT_SCOPE and entry.name.endswith(".toml") and SLUG.fullmatch(entry.name[:-5]):
                if entry.is_file(follow_symlinks=False):
                    paths.append(f"{scope}/{entry.name}")
    return paths


def read_source(root_fd, path, budget):
    *parents, name = source_components(path)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with directory(parents, parent=root_fd) as folder, os.fdopen(os.open(name, flags, dir_fd=folder), "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise Refused("source must be a regular file without hard links")
        if before.st_size > budget:
            raise Refused("source or corpus byte limit exceeded")
        raw = stream.read(budget + 1)
        after = os.fstat(stream.fileno())
    if len(raw) > budget or (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
        len(raw), after.st_mtime_ns, after.st_ctime_ns
    ):
        raise Refused("source changed during read or byte limit exceeded")
    text = raw.decode("utf-8")
    if any(ord(char) < 32 and char not in "\t\r\n" for char in text):
        raise Refused("source must be UTF-8 text")
    if CREDENTIAL.search(text):
        raise Refused("credential-shaped text refused")
    return raw, text


def search(root, paths, scopes, query, limit):
    query_words = terms(query)
    if not 1 <= len(query_words) <= MAX_TERMS or CREDENTIAL.search(query):
        raise Refused("query must contain 1 to 8 non-sensitive search terms")
    if not paths and not scopes:
        raise Refused("explicit source or definition scope required")
    if len(paths) > MAX_FILES or len(scopes) > len(DEFINITION_SCOPES) or not 1 <= limit <= MAX_HITS:
        raise Refused("file, scope or result limit exceeded")
    hits, consumed, matched = [], 0, 0
    with directory(components(root, absolute=True)) as root_fd:
        allowed = list(paths)
        for scope in sorted(set(scopes)):
            allowed.extend(definitions(root_fd, scope))
        allowed = sorted(set(allowed))
        if len(allowed) > MAX_FILES:
            raise Refused("source file count exceeds limit")
        for path in allowed:
            raw, text = read_source(root_fd, path, min(MAX_FILE_BYTES, MAX_CORPUS_BYTES - consumed))
            consumed += len(raw)
            source_digest = hashlib.sha256(raw).hexdigest()
            for line_number, text_line in enumerate(text.split("\n"), 1):
                line = text_line.removesuffix("\r")
                if not query_words <= terms(line):
                    continue
                matched += 1
                if len(hits) >= limit:
                    continue
                line_bytes = line.encode("utf-8")
                hits.append({
                    "path": path,
                    "line": line_number,
                    "source_sha256": source_digest,
                    "line_sha256": hashlib.sha256(line_bytes).hexdigest(),
                    "quote": line if len(line_bytes) <= MAX_QUOTE_BYTES else None,
                })
    return {
        "schema": "gaie.offline-snapshot-research/1",
        "mode": "deterministic-lexical",
        "status": "matched" if hits else "no-results",
        "files_read": len(allowed),
        "bytes_read": consumed,
        "matching_lines": matched,
        "citations": hits,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", required=True, help="absolute caller-approved snapshot directory")
    parser.add_argument("--source", action="append", default=[], help="explicit relative snapshot or definition")
    parser.add_argument("--definition-scope", choices=DEFINITION_SCOPES, action="append", default=[])
    parser.add_argument("--limit", type=int, default=6)
    args = parser.parse_args()
    try:
        raw_query = sys.stdin.buffer.read(MAX_QUERY_BYTES + 1)
        if len(raw_query) > MAX_QUERY_BYTES:
            raise Refused("query exceeds byte limit")
        result = search(args.root, args.source, args.definition_scope, raw_query.decode("utf-8"), args.limit)
    except (OSError, UnicodeError, Refused) as error:
        reason = str(error) if isinstance(error, Refused) else "source unavailable, linked or invalid UTF-8"
        print(json.dumps({"status": "refused", "reason": reason}))
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
