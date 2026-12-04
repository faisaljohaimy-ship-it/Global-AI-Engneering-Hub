"""Cache a bounded, explicitly authorized snapshot scope for repeated offline citation queries.

SPDX-License-Identifier: MIT
"""

import argparse
from contextlib import closing, contextmanager
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import sys
import time

sys.path.insert(0, os.fspath(Path(__file__).resolve().parent))
import search


SCHEMA = b"gaie.snapshot-index/1\n"
ID = 0x47414945
MAX_INDEX_BYTES = 16 * 1024 * 1024
MAX_LINES = 20_000
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}\.sqlite3\Z")
SOURCE_SQL = "SELECT path, device, inode, size, mtime, ctime, digest FROM sources ORDER BY path"
MATCH_SQL = """
    SELECT lines.path, lines.number, lines.digest
    FROM terms JOIN lines ON terms.rowid = lines.rowid
    WHERE terms MATCH ? ORDER BY lines.path, lines.number LIMIT ?
"""


class CacheUnavailable(Exception):
    """The index cannot answer within the current explicit scope."""


def authorized_paths(paths):
    if not 1 <= len(paths) <= search.MAX_FILES or len(set(paths)) != len(paths):
        raise search.Refused("supply distinct, explicit source paths within the source limit")
    for path in paths:
        search.source_components(path)
    return sorted(paths)


@contextmanager
def index_folder(index):
    *parents, name = search.components(index, absolute=True)
    if not parents or not NAME.fullmatch(name):
        raise search.Refused("use a named .sqlite3 index under a private directory")
    with search.directory(parents) as folder:
        info = os.fstat(folder)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise search.Refused("index directory must be owned by the caller with mode 0700")
        yield folder, name


def snapshot_id(root):
    info = os.fstat(root)
    return info.st_dev, info.st_ino


def source_identity(root, path):
    *parents, name = search.source_components(path)
    with search.directory(parents, parent=root) as folder:
        info = os.stat(name, dir_fd=folder, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise search.Refused("source must be a regular file without hard links")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def token_hash(word):
    # One ASCII FTS term per exact lexical term, with no source prose stored.
    return "t" + fingerprint(word.encode("utf-8"))


def new_database():
    db = sqlite3.connect(":memory:")
    if hasattr(db, "setconfig"):
        db.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
    db.execute("PRAGMA trusted_schema=OFF")
    return db


def populate(db, root, paths):
    db.executescript(f"""
        PRAGMA page_size=4096;
        PRAGMA application_id={ID};
        PRAGMA max_page_count={MAX_INDEX_BYTES // 4096};
        CREATE TABLE origin(device INTEGER, inode INTEGER);
        CREATE TABLE sources(
            path TEXT PRIMARY KEY, device INTEGER, inode INTEGER, size INTEGER,
            mtime INTEGER, ctime INTEGER, digest TEXT
        );
        CREATE TABLE lines(rowid INTEGER PRIMARY KEY, path TEXT, number INTEGER, digest TEXT);
        CREATE VIRTUAL TABLE terms USING fts5(words, content='', tokenize='ascii');
    """)
    db.execute("INSERT INTO origin VALUES (?, ?)", snapshot_id(root))
    identities = {}
    consumed = total_lines = indexed = 0
    for path in paths:
        identity = source_identity(root, path)
        raw, text = search.read_source(root, path, min(search.MAX_FILE_BYTES, search.MAX_CORPUS_BYTES - consumed))
        consumed += len(raw)
        identities[path] = identity
        db.execute("INSERT INTO sources VALUES (?, ?, ?, ?, ?, ?, ?)", (path, *identity, fingerprint(raw)))
        lines = text.split("\n")
        total_lines += len(lines)
        if total_lines > MAX_LINES:
            raise search.Refused("snapshot exceeds index line limit")
        for number, raw_line in enumerate(lines, 1):
            line = raw_line.removesuffix("\r")
            tokens = search.terms(line)
            if tokens:
                indexed += 1
                db.execute("INSERT INTO lines VALUES (?, ?, ?, ?)", (indexed, path, number, fingerprint(line.encode())))
                db.execute("INSERT INTO terms(rowid, words) VALUES (?, ?)",
                           (indexed, " ".join(token_hash(word) for word in sorted(tokens))))
    if any(source_identity(root, path) != identity for path, identity in identities.items()):
        raise search.Refused("snapshot changed during index build")
    db.commit()
    return consumed, indexed


def check_file(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o600):
        raise CacheUnavailable("index-file-refused")


def save_index(folder, name, image):
    if len(image) > MAX_INDEX_BYTES:
        raise search.Refused("index exceeds byte limit")
    read_flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        with os.fdopen(os.open(name, read_flags, dir_fd=folder), "rb") as existing:
            check_file(os.fstat(existing.fileno()))
            if existing.read(len(SCHEMA)) != SCHEMA:
                raise CacheUnavailable("index-format-refused")
    except FileNotFoundError:
        pass
    temporary = f".gaie-{secrets.token_hex(12)}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW
    handle = os.open(temporary, flags, 0o600, dir_fd=folder)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(SCHEMA)
            stream.write(hashlib.sha256(image).digest())
            stream.write(image)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, name, src_dir_fd=folder, dst_dir_fd=folder)
    finally:
        try:
            os.unlink(temporary, dir_fd=folder)
        except FileNotFoundError:
            pass


def load_index(folder, name):
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        with os.fdopen(os.open(name, flags, dir_fd=folder), "rb") as stream:
            info = os.fstat(stream.fileno())
            check_file(info)
            maximum = MAX_INDEX_BYTES + len(SCHEMA) + 32
            if info.st_size > maximum:
                raise CacheUnavailable("index-byte-limit")
            payload = stream.read(maximum + 1)
    except FileNotFoundError as error:
        raise CacheUnavailable("index-missing") from error
    except OSError as error:
        raise CacheUnavailable("index-file-refused") from error
    size = len(SCHEMA) + 32
    image = payload[size:]
    checksum = payload[len(SCHEMA):size]
    if (not payload.startswith(SCHEMA) or len(payload) > maximum
            or not hmac.compare_digest(checksum, hashlib.sha256(image).digest())):
        raise CacheUnavailable("index-corrupt")
    return image


def build(index, root_path, paths):
    with index_folder(index) as (folder, name), search.directory(search.components(root_path, absolute=True)) as root:
        with closing(new_database()) as db:
            consumed, indexed = populate(db, root, paths)
            image = db.serialize()
        save_index(folder, name, image)
    return {
        "status": "indexed",
        "mode": "persistent-local-fts5",
        "documents": len(paths),
        "bytes_read": consumed,
        "indexed_lines": indexed,
        "index_bytes": len(image) + len(SCHEMA) + 32,
    }


def manifest(db, root, paths):
    if (db.execute("PRAGMA application_id").fetchone() != (ID,)
            or db.execute("SELECT * FROM origin LIMIT 2").fetchall() != [snapshot_id(root)]):
        raise CacheUnavailable("snapshot-root-mismatch")
    rows = db.execute(SOURCE_SQL + " LIMIT ?", (search.MAX_FILES + 1,)).fetchall()
    if [row[0] for row in rows] != paths:
        raise CacheUnavailable("snapshot-scope-mismatch")
    recorded = {row[0]: (row[1:-1], row[-1]) for row in rows}
    check_identities(root, recorded)
    return recorded


def check_identities(root, recorded):
    if any(source_identity(root, path) != identity for path, (identity, _) in recorded.items()):
        raise CacheUnavailable("snapshot-stale")


def verified_citations(root, rows, recorded, words):
    citations = []
    contents = {}
    for path, number, digest in rows:
        if path not in recorded or type(number) is not int or not 1 <= number <= MAX_LINES:
            raise CacheUnavailable("index-citation-mismatch")
        if path not in contents:
            raw, text = search.read_source(root, path, search.MAX_FILE_BYTES)
            if fingerprint(raw) != recorded[path][1]:
                raise CacheUnavailable("snapshot-stale")
            contents[path] = text.split("\n")
        lines = contents[path]
        if number > len(lines):
            raise CacheUnavailable("index-citation-mismatch")
        line = lines[number - 1].removesuffix("\r")
        encoded = line.encode("utf-8")
        if fingerprint(encoded) != digest or not words <= search.terms(line):
            raise CacheUnavailable("index-citation-mismatch")
        citations.append({
            "path": path,
            "line": number,
            "source_sha256": recorded[path][1],
            "line_sha256": digest,
            "quote": line if len(encoded) <= search.MAX_QUOTE_BYTES else None,
        })
    return citations, len(contents)


def indexed_query(index, root_path, paths, words, limit):
    with index_folder(index) as (folder, name):
        image = load_index(folder, name)
    with closing(new_database()) as db, search.directory(search.components(root_path, absolute=True)) as root:
        db.deserialize(image)
        db.execute("PRAGMA query_only=ON")
        deadline = time.monotonic() + 3
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        recorded = manifest(db, root, paths)
        terms = " AND ".join(token_hash(word) for word in sorted(words))
        rows = db.execute(MATCH_SQL, (terms, limit)).fetchall()
        count = db.execute("SELECT count(*) FROM terms WHERE terms MATCH ?", (terms,)).fetchone()[0]
        citations, verified = verified_citations(root, rows, recorded, words)
        check_identities(root, recorded)
    return {
        "schema": "gaie.offline-snapshot-research/1",
        "mode": "persistent-local-fts5",
        "status": "matched" if citations else "no-results",
        "scope_files_checked": len(paths),
        "citation_files_hashed": verified,
        "matching_lines": count,
        "citations": citations,
    }


def query(index, root, paths, text, limit):
    words = search.terms(text)
    if not 1 <= len(words) <= search.MAX_TERMS or search.CREDENTIAL.search(text):
        raise search.Refused("query must contain 1 to 8 non-sensitive search terms")
    try:
        return indexed_query(index, root, paths, words, limit)
    except CacheUnavailable as error:
        reason = str(error)
    except sqlite3.Error:
        reason = "index-unavailable"
    except (OSError, search.Refused, UnicodeError):
        reason = "scope-unavailable"
    result = search.search(root, paths, [], text, limit)
    result.update(mode="deterministic-lexical-fallback", reason=reason)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("build", "query"):
        child = commands.add_parser(command)
        child.add_argument("--root", required=True)
        child.add_argument("--source", action="append", required=True)
        child.add_argument("--index", required=True)
        if command == "query":
            child.add_argument("--limit", type=int, choices=range(1, search.MAX_HITS + 1), default=6)
    args = parser.parse_args()
    try:
        paths = authorized_paths(args.source)
        if args.command == "build":
            result = build(args.index, args.root, paths)
        else:
            raw = sys.stdin.buffer.read(search.MAX_QUERY_BYTES + 1)
            if len(raw) > search.MAX_QUERY_BYTES:
                raise search.Refused("query exceeds byte limit")
            result = query(args.index, args.root, paths, raw.decode("utf-8"), args.limit)
    except (OSError, sqlite3.Error, search.Refused, CacheUnavailable, UnicodeError):
        print(json.dumps({"status": "refused", "reason": "source-or-index-refused"}))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
