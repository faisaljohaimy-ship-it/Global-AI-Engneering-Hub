"""Deterministic defect detectors over a target directory (L17 Self-Healing, stdlib only).

Static detectors read files and never execute them: broken routes, dead code,
duplicate components, dependency conflicts, security regressions, SQLite schema and
query smoke checks (in-memory database, ``EXPLAIN`` only) and media checks.
Runtime detectors (broken APIs, failed integrations, memory growth, performance)
execute target code only through :class:`Sandbox`: a fixed driver started in the
governor's OS sandbox (``governor.sandbox_run``: own user, mount, pid and network
namespaces, a private loopback, the target read-only, one writable per-run directory,
an exact minimal environment, limits). Where the host cannot build that sandbox a
run is refused; the process-only mode (scrubbed environment and a Python-level
socket guard, no OS isolation) runs only on an explicit, audited opt-in and every
result records the isolation actually used. ``run_all`` runs them only when the
caller passes ``runtime=True`` (``heal`` does so on a disposable copy).
Every finding is ``{id, key, detector, kind, location, evidence, severity}``;
evidence never contains a matched secret value.
SPDX-License-Identifier: MIT
"""

import ast
import base64
import collections
import contextlib
import copy
import errno
import html.parser
import http.client
import json
import math
import os
import pathlib
import re
import resource
import secrets
import select
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
import weakref

from . import governor
from .orchestration import SECRET, sha
from scripts.security_scan import python_findings, secret_findings

SEVERITIES = ("info", "low", "medium", "high", "critical")
DETECTORS = ("broken-routes", "broken-apis", "dead-code", "duplicates", "dependencies", "memory",
             "performance", "security", "database", "media", "integrations")
RUNTIME = frozenset({"broken-apis", "integrations", "memory", "performance"})
MANIFEST = "healing.json"
MAX_FILES = 5000
MAX_FILE_BYTES = 1024 * 1024
MAX_RESULT_BYTES = 16 * 1024 * 1024
SKIP_DIRS = frozenset({".git", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache", ".pytest_cache"})
TEXT_SUFFIXES = frozenset({".py", ".js", ".mjs", ".cjs", ".ts", ".json", ".toml", ".cfg", ".ini", ".yml",
                           ".yaml", ".env", ".sh", ".txt", ".html", ".htm", ".sql", ".npmrc"})
MEDIA_SIGNATURES = {
    ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"), ".webm": (b"\x1a\x45\xdf\xa3",), ".mkv": (b"\x1a\x45\xdf\xa3",),
    ".ogg": (b"OggS",), ".flac": (b"fLaC",), ".mp3": (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"),
    ".wav": (b"RIFF",), ".webp": (b"RIFF",), ".mp4": (), ".mov": (), ".m4a": (),
}
METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"})
SHAPE_TYPES = {"str": (str,), "int": (int,), "float": (float,), "number": (int, float), "bool": (bool,),
               "list": (list,), "dict": (dict,), "null": (type(None),), "any": (object,)}
TEMPLATES = frozenset({"sql-scalar", "sql-rows", "static-json"})
CONVENTION = "conn-query->status-type-body"
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
ROUTE_PATH = re.compile(r"/[A-Za-z0-9_./~-]{0,200}")
PROBE_PATH = re.compile(r"/[A-Za-z0-9_./~-]{0,200}(?:\?[A-Za-z0-9_.~%=&-]{0,200})?")
SQL_START = re.compile(r"^\s*(?:SELECT|INSERT|UPDATE|DELETE|REPLACE|WITH)\b", re.I)
TLS_TEXT = re.compile(r"NODE_TLS_REJECT_UNAUTHORIZED[\"']?\]?\s*[:=]\s*[\"']?0\b|PYTHONHTTPSVERIFY[\"']?\]?\s*[:=]\s*[\"']?0\b"
                      r"|rejectUnauthorized\s*:\s*false\b|strict-ssl\s*=\s*false\b|\bcurl\b[^\n]*\s(?:-k|--insecure)\b"
                      r"|\bwget\b[^\n]*--no-check-certificate", re.I)
JS_EVAL = re.compile(r"(?<![\w.])eval\s*\(|\bnew\s+Function\s*\(")
SECURITY_KINDS = {"subprocess-shell": ("shell-execution", "high"), "implicit-shell": ("shell-execution", "high"),
                  "pickle-deserialization": ("unsafe-deserialization", "high"),
                  "unsafe-yaml-loader": ("unsafe-deserialization", "high"),
                  "insecure-temporary-name": ("insecure-temp-file", "medium")}


class DetectorError(ValueError):
    """Malformed manifest or spec, unsafe path, or unusable target."""


# --------------------------------------------------------------------------- helpers

def _need(condition, message):
    if not condition:
        raise DetectorError(message)


def _pairs(rows):
    result = {}
    for key, value in rows:
        _need(key not in result, "Duplicate JSON key")
        result[key] = value
    return result


def _load_json(root, rel):
    path = _inside(root, rel)
    _need(path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_FILE_BYTES, f"{rel}: bounded regular file required")
    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(DetectorError("Invalid JSON number")))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise DetectorError(f"{rel}: invalid JSON") from error


def rel_path(value, field="path"):
    """Validate a POSIX path relative to the target (no '..', no absolute, no backslash)."""
    _need(isinstance(value, str) and 0 < len(value) <= 255 and "\\" not in value and "\0" not in value, f"{field}: unsafe relative path")
    _need(not value.startswith("/") and all(part not in ("", ".", "..") for part in value.split("/")), f"{field}: unsafe relative path")
    return value


def _inside(root, rel):
    root = pathlib.Path(root).resolve()
    path = (root / rel_path(rel)).resolve()
    _need(path == root or root in path.parents, f"{rel}: path escapes the target")
    return path


def _obj(value, required, optional=(), field="object"):
    _need(isinstance(value, dict), f"{field}: object required")
    keys = set(value)
    _need(set(required) <= keys <= set(required) | set(optional), f"{field}: fields must be {sorted(required)} plus optional {sorted(optional)}")
    return value


def _int(value, low, high, field):
    _need(type(value) is int and low <= value <= high, f"{field}: integer {low}..{high} required")
    return value


def _number(value, low, high, field):
    _need(not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and low <= value <= high,
          f"{field}: finite number {low}..{high} required")
    return value


def _redact(text, limit=400):
    text = (text or "")[-limit:]
    if SECRET.search(text) or secret_findings("output.txt", text):
        return "[redacted: credential-shaped output]"
    return "".join(char if char >= " " or char in "\n\t" else "?" for char in text)


def list_files(root):
    """Regular files under root (sorted, POSIX relative); symlinks and caches are skipped."""
    root = pathlib.Path(root).resolve()
    _need(root.is_dir(), "target must be a directory")
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not os.path.islink(os.path.join(dirpath, d)))
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            if os.path.islink(full) or name.endswith((".pyc", ".pyo")):
                continue
            out.append(pathlib.Path(full).relative_to(root).as_posix())
            _need(len(out) <= MAX_FILES, "target has too many files")
    return sorted(out)


def read_text(root, rel):
    path = pathlib.Path(root) / rel
    try:
        if path.is_symlink() or path.stat().st_size > MAX_FILE_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _under(rel, directory):
    return bool(directory) and (rel == directory or rel.startswith(directory.rstrip("/") + "/"))


def finding(detector, kind, path, line, symbol, evidence, severity):
    """Build one finding; ``key`` is stable across line moves, ``id`` is unique per location."""
    _need(severity in SEVERITIES and detector in DETECTORS, "Unknown severity or detector")
    location = {"path": path, "line": line, "symbol": symbol}
    key = sha({"detector": detector, "kind": kind, "path": path, "symbol": symbol})[:16]
    return {"id": f"{kind}-{sha({'key': key, 'line': line, 'evidence': evidence})[:12]}", "key": key, "detector": detector,
            "kind": kind, "location": location, "evidence": evidence, "severity": severity}


def _report(detector, status, findings=(), reason=None, method="", extra=None):
    unique = {row["id"]: row for row in findings}
    rows = sorted(unique.values(), key=lambda row: (row["location"]["path"], row["location"]["line"] or 0, row["kind"], row["id"]))
    report = {"detector": detector, "status": status, "reason": reason, "method": method, "findings": rows}
    if extra:
        report.update(extra)
    return report


def _parse(source):
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return None


def _python_modules(root, files, exclude=None):
    modules = {}
    for rel in files:
        if rel.endswith(".py") and not _under(rel, exclude):
            source = read_text(root, rel)
            tree = _parse(source) if source is not None else None
            if tree is not None:
                modules[rel] = (source, tree)
    return modules


# --------------------------------------------------------------------------- manifest and specs

def load_manifest(root):
    """Read and validate ``healing.json`` (optional); returns {} when absent."""
    root = pathlib.Path(root).resolve()
    if not (root / MANIFEST).exists():
        return {}
    return validate_manifest(_load_json(root, MANIFEST), root)


def validate_manifest(manifest, root):
    optional = {"name", "app", "route_spec", "links", "contracts", "dependencies", "database", "memory",
                "performance", "security_baseline", "entrypoints"}
    _obj(manifest, {"schema_version"}, optional, "manifest")
    _need(manifest["schema_version"] == 1 and type(manifest["schema_version"]) is int, "manifest: unknown schema_version")
    if "name" in manifest:
        _need(isinstance(manifest["name"], str) and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", manifest["name"]), "manifest.name: slug required")
    if "app" in manifest:
        app = _obj(manifest["app"], {"script"}, {"args", "ready_path", "routes_module", "routes_variable", "startup_timeout_s"}, "manifest.app")
        _need(rel_path(app["script"], "app.script").endswith(".py"), "app.script: Python file required")
        args = app.get("args", [])
        _need(isinstance(args, list) and len(args) <= 20 and all(isinstance(a, str) and len(a) <= 200 for a in args), "app.args: bounded strings")
        for arg in args:
            _need(set(re.findall(r"\{([^}]*)\}", arg)) <= {"port", "db"}, "app.args: only {port} and {db} placeholders")
        _need(ROUTE_PATH.fullmatch(app.get("ready_path", "/")) is not None, "app.ready_path: absolute route path")
        _need(rel_path(app.get("routes_module", app["script"]), "app.routes_module").endswith(".py"), "app.routes_module: Python file")
        _need(IDENTIFIER.fullmatch(app.get("routes_variable", "ROUTES")) is not None, "app.routes_variable: identifier")
        _number(app.get("startup_timeout_s", 10), 1, 60, "app.startup_timeout_s")
    for field in ("route_spec", "contracts", "security_baseline"):
        if field in manifest:
            _need(rel_path(manifest[field], field).endswith(".json"), f"{field}: JSON file")
    if "links" in manifest:
        _need(isinstance(manifest["links"], list) and len(manifest["links"]) <= 20, "links: bounded list")
        for item in manifest["links"]:
            rel_path(item, "links")
    if "dependencies" in manifest:
        deps = _obj(manifest["dependencies"], {"requirements"}, {"lock"}, "manifest.dependencies")
        _need(isinstance(deps["requirements"], list) and 0 < len(deps["requirements"]) <= 20, "dependencies.requirements: list")
        for item in deps["requirements"] + ([deps["lock"]] if "lock" in deps else []):
            rel_path(item, "dependencies")
    if "database" in manifest:
        database = _obj(manifest["database"], {"schema"}, (), "manifest.database")
        _need(isinstance(database["schema"], list) and len(database["schema"]) <= 20, "database.schema: list")
        for item in database["schema"]:
            rel_path(item, "database.schema")
    if "memory" in manifest:
        _need(isinstance(manifest["memory"], list) and len(manifest["memory"]) <= 20, "memory: bounded list")
        for row in manifest["memory"]:
            _callable_spec(row, {"calls", "threshold_bytes"}, "memory")
            _int(row["calls"], 10, 100000, "memory.calls")
            _int(row["threshold_bytes"], 1024, 10 ** 9, "memory.threshold_bytes")
    if "performance" in manifest:
        _obj(manifest["performance"], {"baseline"}, (), "manifest.performance")
        _need(rel_path(manifest["performance"]["baseline"], "performance.baseline").endswith(".json"), "performance.baseline: JSON")
    if "entrypoints" in manifest:
        _need(isinstance(manifest["entrypoints"], list) and len(manifest["entrypoints"]) <= 100
              and all(isinstance(e, str) and IDENTIFIER.fullmatch(e) for e in manifest["entrypoints"]), "entrypoints: identifiers")
    return manifest


def _callable_spec(row, extra, field):
    _obj(row, {"module", "function"} | set(extra), {"args"}, field)
    _need(isinstance(row["module"], str) and re.fullmatch(r"[A-Za-z_][\w]*(?:\.[A-Za-z_]\w*){0,5}", row["module"]), f"{field}.module: dotted name")
    _need(isinstance(row["function"], str) and re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?", row["function"]), f"{field}.function: name")
    args = row.get("args", [])
    _need(isinstance(args, list) and len(args) <= 16 and len(json.dumps(args)) <= 4096, f"{field}.args: bounded JSON list")
    return row


def load_route_spec(root, rel):
    """Validate a declared route spec (``routes.json``)."""
    spec = _obj(_load_json(root, rel), {"schema_version", "routes"}, {"module", "table", "handler_convention"}, "route spec")
    _need(spec["schema_version"] == 1 and type(spec["schema_version"]) is int, "route spec: unknown schema_version")
    _need(isinstance(spec["routes"], list) and len(spec["routes"]) <= 200, "route spec: bounded routes list")
    seen = set()
    for row in spec["routes"]:
        _obj(row, {"method", "path", "handler", "response"}, {"implementation", "probe"}, "route")
        _need(row["method"] in METHODS and ROUTE_PATH.fullmatch(row["path"] or "") is not None, "route: method and path")
        _need(IDENTIFIER.fullmatch(row["handler"]) is not None, "route.handler: identifier")
        _need((row["method"], row["path"]) not in seen, "route spec: duplicate route")
        seen.add((row["method"], row["path"]))
        response = _obj(row["response"], set(), {"status", "type", "shape", "content_type"}, "route.response")
        _int(response.get("status", 200), 100, 599, "route.response.status")
        _need(response.get("type", "json") in ("json", "html", "text"), "route.response.type")
        _shape(response.get("shape", {}))
        if "probe" in row:
            _need(PROBE_PATH.fullmatch(row["probe"]) is not None and row["probe"].split("?")[0] == row["path"], "route.probe: path with query")
        if "implementation" in row:
            impl = _obj(row["implementation"], {"template"}, {"query", "field", "body"}, "route.implementation")
            _need(impl["template"] in TEMPLATES, "route.implementation.template: unknown template")
    return spec


def _shape(shape):
    _need(isinstance(shape, dict) and len(shape) <= 50, "shape: object")
    for key, kind in shape.items():
        _need(isinstance(key, str) and 0 < len(key) <= 64 and kind in SHAPE_TYPES, "shape: key -> known type")
    return shape


def shape_mismatches(value, shape):
    if not isinstance(value, dict):
        return ["body-not-object"] if shape else []
    out = []
    for key, kind in sorted(shape.items()):
        if key not in value:
            out.append(f"missing:{key}")
        elif kind != "any" and (not isinstance(value[key], SHAPE_TYPES[kind]) or isinstance(value[key], bool) and kind in ("int", "float", "number")):
            out.append(f"type:{key}")
    return out


# --------------------------------------------------------------------------- broken routes

def route_table(source, variable="ROUTES"):
    """Return (table node, entries) for a module-level literal dict route table, else (None, [])."""
    tree = _parse(source)
    if tree is None:
        return None, []
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if any(isinstance(t, ast.Name) and t.id == variable for t in targets) and isinstance(node.value, ast.Dict):
            entries = []
            for key, value in zip(node.value.keys, node.value.values):
                method, path = "GET", None
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    path = key.value
                elif isinstance(key, ast.Tuple) and len(key.elts) == 2 and all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in key.elts):
                    method, path = key.elts[0].value.upper(), key.elts[1].value
                handler = value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else value.id if isinstance(value, ast.Name) else None
                if path is not None:
                    entries.append({"method": method, "path": path, "handler": handler, "line": key.lineno})
            return node, entries
    return None, []


def _module_names(tree):
    defined, imported = set(), set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                defined.update(n.id for n in ast.walk(target) if isinstance(n, ast.Name))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            imported.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
    return defined, imported


class _Links(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name in ("href", "src", "action") and isinstance(value, str):
                self.links.append((value, self.getpos()[0]))


def internal_links(root, files, scopes=None):
    links = []
    for rel in files:
        if not rel.endswith((".html", ".htm")) or scopes and not any(_under(rel, scope) for scope in scopes):
            continue
        parser = _Links()
        try:
            parser.feed(read_text(root, rel) or "")
            parser.close()
        except (ValueError, AssertionError):
            continue
        for value, line in parser.links:
            if value.startswith("/") and not value.startswith("//"):
                links.append({"path": urllib.parse.urlsplit(value).path, "file": rel, "line": line})
    return links


def detect_broken_routes(root, files=None, manifest=None):
    """Route table vs handler definitions vs declared spec vs internal links (static)."""
    root, manifest = pathlib.Path(root).resolve(), manifest or {}
    files = list_files(root) if files is None else files
    app = manifest.get("app", {})
    module = app.get("routes_module", app.get("script", "app.py"))
    variable = app.get("routes_variable", "ROUTES")
    source = read_text(root, module) if module in files else None
    table, entries = route_table(source, variable) if source is not None else (None, [])
    if table is None:
        return _report("broken-routes", "not-configured", reason=f"no literal route table {variable} in {module}", method="static-ast")
    defined, imported = _module_names(ast.parse(source))
    spec = load_route_spec(root, manifest["route_spec"]) if manifest.get("route_spec") else None
    links = internal_links(root, files, manifest.get("links"))
    routed = {(row["method"], row["path"]) for row in entries}
    paths = {row["path"] for row in entries}
    out, seen = [], {}
    for row in entries:
        key = (row["method"], row["path"])
        if key in seen:
            out.append(finding("broken-routes", "duplicate-route", module, row["line"], f"{key[0]} {key[1]}", {"route": row["path"], "method": row["method"], "first_line": seen[key]}, "medium"))
        seen.setdefault(key, row["line"])
        handler = row["handler"]
        if handler is None or handler not in defined | imported:
            declared = spec is not None and any(r["method"] == row["method"] and r["path"] == row["path"] for r in spec["routes"])
            linked = sorted({link["file"] for link in links if link["path"] == row["path"]})
            out.append(finding("broken-routes", "missing-route-handler", module, row["line"], handler or "<non-literal>",
                               {"route": row["path"], "method": row["method"], "handler": handler, "spec_declares": declared, "linked_from": linked}, "high"))
    if spec is not None:
        spec_routes = {(r["method"], r["path"]) for r in spec["routes"]}
        for row in spec["routes"]:
            if (row["method"], row["path"]) not in routed:
                out.append(finding("broken-routes", "route-missing-from-table", manifest["route_spec"], None, f"{row['method']} {row['path']}",
                                   {"route": row["path"], "method": row["method"], "handler": row["handler"]}, "high"))
        for row in entries:
            if (row["method"], row["path"]) not in spec_routes:
                out.append(finding("broken-routes", "undeclared-route", module, row["line"], f"{row['method']} {row['path']}", {"route": row["path"], "method": row["method"]}, "low"))
    for link in links:
        static = ".." not in link["path"].split("/") and (root / link["path"].lstrip("/")).is_file()
        if link["path"] not in paths and not static:
            out.append(finding("broken-routes", "broken-internal-link", link["file"], link["line"], link["path"], {"route": link["path"]}, "medium"))
    return _report("broken-routes", "ran", out, method="static-ast+html", extra={"routes": len(entries), "links_checked": len(links)})


# --------------------------------------------------------------------------- dead code and duplicates

_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def detect_dead_code(root, files=None, *, tests_dir=None, entrypoints=()):
    """Top-level definitions with no static reference anywhere (code, strings, text files).

    ``proof`` is ``no-static-reference`` only when no module uses dynamic name access
    (``globals()``, ``vars()``, ``getattr`` with a computed name, ``eval``/``exec``,
    computed imports); otherwise the candidate is ``unproven-dynamic-access``.
    """
    root = pathlib.Path(root).resolve()
    files = list_files(root) if files is None else files
    modules = _python_modules(root, files)
    refs, dynamic_local, dynamic_global = set(), set(), False
    words = set()
    for rel in files:
        if not rel.endswith(".py") and pathlib.PurePosixPath(rel).suffix in TEXT_SUFFIXES:
            words.update(IDENT.findall(read_text(root, rel) or ""))
    exported = {}
    for rel, (_, tree) in modules.items():
        for top in tree.body:
            owner = top.name if isinstance(top, _DEFS) else None
            for node in ast.walk(top):
                if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Store):
                    refs.add((node.id, rel, owner))
                elif isinstance(node, ast.Attribute):
                    refs.add((node.attr, rel, owner))
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    refs.update((word, rel, owner) for word in IDENT.findall(node.value[:4000]))
                elif isinstance(node, ast.ImportFrom):
                    refs.update((alias.name, rel, None) for alias in node.names)
                elif isinstance(node, ast.Call):
                    name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
                    computed = len(node.args) < 2 or not isinstance(node.args[1], ast.Constant)
                    if name in ("globals", "locals", "vars"):
                        dynamic_local.add(rel)
                    elif name in ("eval", "exec") or name == "getattr" and computed or name in ("__import__", "import_module") and node.args and not isinstance(node.args[0], ast.Constant):
                        dynamic_global = True
            if isinstance(top, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in top.targets):
                exported[rel] = {n.value for n in ast.walk(top.value) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    out = []
    for rel, (_, tree) in modules.items():
        if _under(rel, tests_dir):
            continue
        for node in tree.body:
            if not isinstance(node, _DEFS):
                continue
            name = node.name
            if (name.startswith("__") and name.endswith("__") or name.startswith(("test", "setUp", "tearDown")) or name in entrypoints
                    or node.decorator_list or name in exported.get(rel, ()) or name in words):
                continue
            if any(ref_name == name and not (module == rel and owner == name) for ref_name, module, owner in refs):
                continue
            proof = "unproven-dynamic-access" if dynamic_global or rel in dynamic_local else "no-static-reference"
            out.append(finding("dead-code", "dead-code", rel, node.lineno, name,
                               {"definition": "class" if isinstance(node, ast.ClassDef) else "function",
                                "lines": [node.lineno, node.end_lineno], "references": 0, "proof": proof}, "low"))
    return _report("dead-code", "ran", out, method="static-ast-reference-scan",
                   extra={"dynamic_access": sorted(dynamic_local) + (["<global>"] if dynamic_global else [])})


def normalized_hash(node):
    """SHA-256 of a definition with its name, docstring and local names alpha-renamed."""
    node = copy.deepcopy(node)
    body = getattr(node, "body", [])
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
        node.body = body[1:] or [ast.Pass()]
    local = {n.arg for n in ast.walk(node) if isinstance(n, ast.arg)}
    local |= {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del))}
    mapping = {}
    for sub in ast.walk(node):
        if isinstance(sub, ast.arg):
            sub.arg, sub.annotation = mapping.setdefault(sub.arg, f"_{len(mapping)}"), None
        elif isinstance(sub, ast.Name) and sub.id in local:
            sub.id = mapping.setdefault(sub.id, f"_{len(mapping)}")
    node.name, node.decorator_list = "_", []
    if hasattr(node, "returns"):
        node.returns = None
    dump = ast.dump(node, annotate_fields=False, include_attributes=False)
    return sha(dump), sum(1 for _ in ast.walk(node))


def detect_duplicates(root, files=None, *, tests_dir=None, min_nodes=24):
    """Groups of functions/methods whose normalized AST is identical."""
    root = pathlib.Path(root).resolve()
    files = list_files(root) if files is None else files
    groups = {}
    for rel, (_, tree) in _python_modules(root, files, exclude=tests_dir).items():
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                digest, size = normalized_hash(node)
                if size >= min_nodes:
                    groups.setdefault(digest, []).append({"path": rel, "line": node.lineno, "symbol": node.name})
    out = []
    for digest, members in sorted(groups.items()):
        if len(members) > 1:
            members.sort(key=lambda row: (row["path"], row["line"]))
            first = members[0]
            out.append(finding("duplicates", "duplicate-component", first["path"], first["line"], first["symbol"],
                               {"normalized_sha256": digest, "members": members}, "low"))
    return _report("duplicates", "ran", out, method="normalized-ast-sha256")


# --------------------------------------------------------------------------- dependencies

_VERSION = re.compile(r"v?(\d+(?:\.\d+){0,5})(?:[-_.]?(a|b|rc|c|alpha|beta|pre|preview)[-_.]?(\d*))?"
                      r"(?:[-_.]?(post|rev|r)[-_.]?(\d*))?(?:[-_.]?(dev)[-_.]?(\d*))?(?:\+[a-z0-9.]+)?", re.I)
_REQUIREMENT = re.compile(r"([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s*(?:\[[^\]]*\])?\s*(.*)")
_SPECIFIER = re.compile(r"(===|==|!=|~=|>=|<=|>|<)\s*([A-Za-z0-9*+!._-]+)")


def canonical_name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def version_key(text):
    """Comparable key for a PEP 440-style version (release, pre, post, dev); None if unparseable."""
    match = _VERSION.fullmatch(text.strip()) if isinstance(text, str) else None
    if not match:
        return None
    release = [int(part) for part in match[1].split(".")]
    while len(release) > 1 and release[-1] == 0:
        release.pop()
    pre = ({"a": 0, "alpha": 0, "b": 1, "beta": 1}.get(match[2].lower(), 2), int(match[3] or 0)) if match[2] else (3, 0)
    if match[6] and not match[2] and not match[4]:
        pre = (-1, 0)
    return (tuple(release), pre, int(match[5] or 0) if match[4] else -1, int(match[7] or 0) if match[6] else math.inf)


def satisfies(version, operator, target):
    """True/False when decidable, None when either side is unparseable."""
    if operator == "===":
        return version.strip() == target.strip()
    if operator in ("==", "!=") and target.endswith(".*"):
        prefix, match = target[:-2].split("."), _VERSION.fullmatch(version.strip())
        if not match or not all(part.isdigit() for part in prefix):
            return None
        release = [int(part) for part in match[1].split(".")] + [0] * len(prefix)
        same = release[:len(prefix)] == [int(part) for part in prefix]
        return same if operator == "==" else not same
    left, right = version_key(version), version_key(target)
    if left is None or right is None:
        return None
    if operator == "~=":
        parts = target.split(".")
        if len(parts) < 2:
            return None
        return left >= right and satisfies(version, "==", ".".join(parts[:-1]) + ".*")
    return {"==": left == right, "!=": left != right, ">=": left >= right, "<=": left <= right, ">": left > right, "<": left < right}[operator]


def parse_requirements(root, rel, depth=0, seen=None):
    """Requirement rows {package, name, specs, path, line} from a pip requirements file."""
    seen = set() if seen is None else seen
    if rel in seen or depth > 3:
        return []
    seen.add(rel)
    text = read_text(root, rel)
    _need(text is not None, f"{rel}: readable text required")
    rows, logical, start = [], "", 1
    for number, raw in enumerate(text.splitlines() + [""], 1):
        if not logical:
            start = number
        if raw.rstrip().endswith("\\"):
            logical += raw.rstrip()[:-1] + " "
            continue
        line, logical = (logical + raw), ""
        line = re.sub(r"(^|\s)#.*$", "", line).strip()
        if not line:
            continue
        if re.match(r"(-r|--requirement|-c|--constraint)[\s=]", line):
            include = re.split(r"[\s=]+", line, maxsplit=1)[1].strip()
            nested = str(pathlib.PurePosixPath(rel).parent / include) if "/" in rel else include
            rows.extend(parse_requirements(root, rel_path(os.path.normpath(nested), "requirements include"), depth + 1, seen))
            continue
        if line.startswith("-"):
            continue
        line = re.sub(r"\s--hash[=\s]\S+", "", line.split(";", 1)[0]).strip()
        match = _REQUIREMENT.fullmatch(line)
        if not match or "://" in line or "@" in line:
            rows.append({"package": None, "name": line[:80], "specs": [], "path": rel, "line": start, "unparsed": True})
            continue
        specs, ok = [], True
        for part in filter(None, (piece.strip() for piece in match[2].split(","))):
            spec = _SPECIFIER.fullmatch(part)
            if spec is None:
                ok = False
            else:
                specs.append([spec[1], spec[2]])
        rows.append({"package": canonical_name(match[1]), "name": match[1], "specs": specs, "path": rel, "line": start, "unparsed": not ok})
    return rows


def parse_lock(root, rel):
    """{package: {version, hashed}} from a JSON lock ({packages: ...} or Pipfile.lock) or a hashed text lock."""
    out = {}
    if rel.endswith(".json") or rel.endswith("Pipfile.lock"):
        data = _load_json(root, rel)
        _need(isinstance(data, dict), f"{rel}: lock object required")
        sections = [data["packages"]] if isinstance(data.get("packages"), dict) else [data.get(k) for k in ("default", "develop") if isinstance(data.get(k), dict)]
        for section in sections:
            for name, entry in section.items():
                version = entry.get("version") if isinstance(entry, dict) else entry
                if isinstance(version, str):
                    hashed = isinstance(entry, dict) and any(isinstance(entry.get(k), (str, list)) and entry.get(k) for k in ("sha256", "hashes", "integrity"))
                    out[canonical_name(name)] = {"version": version.lstrip("="), "hashed": bool(hashed)}
        return out
    for row in parse_requirements(root, rel):
        exact = [value for op, value in row["specs"] if op in ("==", "===")]
        if row["package"] and exact:
            out[row["package"]] = {"version": exact[0], "hashed": "--hash" in (read_text(root, rel) or "")}
    return out


def detect_dependencies(root, files=None, manifest=None):
    """Requirement pins vs other pins vs the lock file (no install, no network)."""
    root, manifest = pathlib.Path(root).resolve(), manifest or {}
    files = list_files(root) if files is None else files
    config = manifest.get("dependencies")
    if config is None:
        requirements = [f for f in files if re.fullmatch(r"(?:.*/)?requirements[\w.-]*\.txt", f) and "lock" not in f]
        locks = [f for f in ("requirements.lock.json", "Pipfile.lock", "requirements.lock", "requirements-lock.txt") if f in files]
        config = {"requirements": requirements, **({"lock": locks[0]} if locks else {})}
    if not config["requirements"]:
        return _report("dependencies", "not-configured", reason="no requirements files", method="static-parse")
    rows = [row for rel in config["requirements"] for row in parse_requirements(root, rel)]
    lock = parse_lock(root, config["lock"]) if config.get("lock") else None
    out, pins = [], {}
    for row in rows:
        if row["unparsed"]:
            out.append(finding("dependencies", "unparsed-requirement", row["path"], row["line"], row["name"], {"package": row["package"]}, "low"))
            continue
        if row["package"] is None:
            continue
        for op, value in row["specs"]:
            if op in ("==", "===") and not value.endswith(".*"):
                pins.setdefault(row["package"], []).append((value, row))
        if not row["specs"]:
            out.append(finding("dependencies", "unpinned-requirement", row["path"], row["line"], row["package"], {"package": row["package"]}, "low"))
        if lock is None:
            continue
        locked = lock.get(row["package"])
        if locked is None:
            out.append(finding("dependencies", "unlocked-requirement", row["path"], row["line"], row["package"], {"package": row["package"], "lock": config["lock"]}, "medium"))
            continue
        verdicts = [satisfies(locked["version"], op, value) for op, value in row["specs"]]
        if False in verdicts:
            exact = len(row["specs"]) == 1 and row["specs"][0][0] in ("==", "===") and not row["specs"][0][1].endswith(".*")
            out.append(finding("dependencies", "pin-lock-mismatch" if exact else "range-violation", row["path"], row["line"], row["package"],
                               {"package": row["package"], "required": ",".join(op + value for op, value in row["specs"]),
                                "locked": locked["version"], "lock": config["lock"], "lock_has_integrity": locked["hashed"]}, "high"))
    for package, values in sorted(pins.items()):
        if len({version_key(value) or value for value, _ in values}) > 1:
            first = values[0][1]
            out.append(finding("dependencies", "conflicting-pins", first["path"], first["line"], package,
                               {"package": package, "pins": sorted({f"{row['path']}:{row['line']}=={value}" for value, row in values})}, "high"))
    return _report("dependencies", "ran", out, method="static-parse+pep440-subset", extra={"requirements": len(rows), "locked": None if lock is None else len(lock)})


# --------------------------------------------------------------------------- security

def _fingerprint(kind, rel, rule, line_text):
    return sha({"kind": kind, "path": rel, "rule": rule, "text": sha(line_text.strip())})[:24]


def _python_security(source):
    tree = _parse(source)
    if tree is None:
        return []
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "builtins" else None
            if name in ("eval", "exec"):
                hits.append(("dynamic-code-execution", "high", node.lineno, name))
            for keyword in node.keywords:
                if keyword.arg == "verify" and isinstance(keyword.value, ast.Constant) and keyword.value.value in (False, 0):
                    hits.append(("tls-verification-disabled", "high", node.lineno, "verify-false"))
        elif isinstance(node, (ast.Attribute, ast.Name)):
            name = node.attr if isinstance(node, ast.Attribute) else node.id
            if name in ("_create_unverified_context", "CERT_NONE") and (isinstance(node, ast.Name) or isinstance(node.value, ast.Name) and node.value.id == "ssl"):
                hits.append(("tls-verification-disabled", "high", node.lineno, name))
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and node.value.value is False:
            if any(isinstance(t, ast.Attribute) and t.attr == "check_hostname" for t in node.targets):
                hits.append(("tls-verification-disabled", "high", node.lineno, "check-hostname-false"))
    return hits


def detect_security(root, files=None, *, baseline=None):
    """eval/exec, shell execution, unsafe loaders, credential look-alikes and disabled TLS checks.

    ``baseline`` is an optional collection of fingerprints, read as a multiset: each
    occurrence covers one instance, so a second line identical to a known one (same
    fingerprint) is ``"baseline": "new"`` (a regression) while the first stays
    ``"known"``. A baseline built from an earlier scan lists one fingerprint per finding.
    Matched values are never reported, only the rule, line and a fingerprint.
    """
    root = pathlib.Path(root).resolve()
    files = list_files(root) if files is None else files
    known = None
    if baseline is not None:
        known = {}
        for item in baseline:
            known[item] = known.get(item, 0) + 1
    seen, out = {}, []
    for rel in files:
        suffix = pathlib.PurePosixPath(rel).suffix.lower()
        if suffix not in TEXT_SUFFIXES and not pathlib.PurePosixPath(rel).name.startswith(".env"):
            continue
        source = read_text(root, rel)
        if source is None:
            continue
        lines = source.splitlines() or [""]
        hits = [("hard-coded-secret", "critical", row.line, row.rule) for row in secret_findings(rel, source)]
        if suffix == ".py":
            hits += [SECURITY_KINDS[row.rule] + (row.line, row.rule) for row in python_findings(rel, source) if row.rule in SECURITY_KINDS]
            hits += _python_security(source)
        if suffix in (".js", ".mjs", ".cjs", ".ts", ".html", ".htm"):
            hits += [("dynamic-code-execution", "high", source.count("\n", 0, m.start()) + 1, "js-eval") for m in JS_EVAL.finditer(source)]
        hits += [("tls-verification-disabled", "high", source.count("\n", 0, m.start()) + 1, "tls-text") for m in TLS_TEXT.finditer(source)]
        for kind, severity, line, rule in sorted(set(hits), key=lambda hit: (hit[2], hit[0], hit[3])):
            text = lines[min(max(line, 1), len(lines)) - 1]
            fingerprint = _fingerprint(kind, rel, rule, text)
            seen[fingerprint] = seen.get(fingerprint, 0) + 1
            state = "no-baseline" if known is None else "known" if seen[fingerprint] <= known.get(fingerprint, 0) else "new"
            out.append(finding("security", kind, rel, line, rule, {"rule": rule, "fingerprint": fingerprint, "baseline": state}, severity))
    return _report("security", "ran", out, method="static-ast+pattern (values never reported)")


# --------------------------------------------------------------------------- database

def _bindings(query):
    stripped = re.sub(r"'(?:[^']|'')*'", "''", query)
    named = sorted(set(re.findall(r"[:@$]([A-Za-z_]\w*)", stripped)))
    if named:
        return {name: None for name in named}
    numbered = [int(n) for n in re.findall(r"\?(\d+)", stripped)]
    return (None,) * max([stripped.count("?")] + numbered)


# Target SQL is data. It only ever runs in a throwaway ":memory:" database where nothing can reach a file:
# ATTACH (and VACUUM, which attaches; VACUUM INTO writes a file), DETACH, load_extension and every PRAGMA
# except schema introspection and connection-local switches are denied by an authorizer.
SQL_PRAGMAS_ALLOWED = frozenset({"foreign_keys", "user_version", "table_info", "table_xinfo", "index_list", "index_info",
                                 "index_xinfo", "foreign_key_list"})
SQL_FUNCTIONS_REFUSED = frozenset({"load_extension", "fts3_tokenizer"})
# Read-only pragmas the built-in fts3/fts4/fts5/rtree/geopoly modules prepare for themselves ("PRAGMA 'main'.page_size",
# "PRAGMA 'main'.data_version"). They are allowed only schema-qualified and without a value, only while a statement of
# the script is already running (its own authorizer calls all come before that) and only when that statement uses a
# virtual table of one of these modules, so the script itself never issues them.
SQL_MODULE_PRAGMAS = frozenset({"page_size", "data_version"})
SQL_MODULES = frozenset({"fts3", "fts4", "fts5", "rtree", "rtree_i32", "geopoly"})
SQL_PROGRESS_STEP = 100  # virtual-machine instructions between two progress-handler calls
SQL_WORK_LIMIT = 20_000_000  # virtual-machine instructions per schema script (and per caller statement)
SQL_TIME_LIMIT_S = 5.0  # wall-clock bound per schema script (and per caller statement): the handler and after every statement
SQL_SCRIPTS_TIME_S = 4 * SQL_TIME_LIMIT_S  # all target scripts of one schema_memory call together, their splitting included
SQL_SPLIT_SCAN_LIMIT = 64 * MAX_FILE_BYTES  # total characters presented to SQLite's completeness check per script
SQL_VALUE_LIMIT = 1_000_000  # SQLITE_LIMIT_LENGTH: bytes in one string or blob (and one row)
SQL_STATEMENT_LIMIT = 1_000_000  # SQLITE_LIMIT_SQL_LENGTH: bytes in one statement
SQL_LIKE_PATTERN_LIMIT = 1_000  # SQLITE_LIMIT_LIKE_PATTERN_LENGTH: one LIKE/GLOB match is one opcode (about 1 s at this bound)
SQL_PAGE_LIMIT = 4096  # max_page_count of the main and the temp database (16 MiB each with 4 KiB pages)
SQL_MEMORY_LIMIT = 64 << 20  # measured resident-memory growth of the loader process while one schema script runs
SQL_ADDRESS_HEADROOM = 128 << 20  # the loader's RLIMIT_AS soft limit = its current size + this, while one statement runs
SQL_LOADER_ADDRESS = 256 << 20  # the loader's whole address space: its size once started + this, for its whole life
SQL_LOADER_MARGIN_S = 2.0  # a script's or statement's answer is awaited for its own time bound + this, then the loader is stopped
SQL_LOADER_TIMEOUT_S = 60.0  # wall-clock backstop for the loader's start-up and close answers
SQL_LOADER_FRAME = 64 << 20  # largest answer the engine reads from the loader process
SQL_FETCH_BYTES = 1 << 20  # string and blob bytes the loader sends per batch of result rows (at least one row)


def _process_memory():
    """``(resident, address_space)`` bytes of this process, measured now (Linux ``/proc/self/statm``).

    Elsewhere ``resident`` is the peak resident size from ``getrusage`` and ``address_space`` is None.
    """
    try:
        fd = os.open("/proc/self/statm", os.O_RDONLY | os.O_CLOEXEC)
        try:
            size, resident = (int(field) * os.sysconf("SC_PAGE_SIZE") for field in os.read(fd, 128).split()[:2])
        finally:
            os.close(fd)
        return resident, size
    except (OSError, ValueError):
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak * (1 if sys.platform == "darwin" else 1024), None


class SqlMemoryLimit(sqlite3.OperationalError):
    """A statement on a ``schema_memory`` connection passed its memory bound, or the loader process died running it."""


# The schema loader process (recheck-upgrade-3 N2, N3). It holds the throwaway database: every statement of a target
# script, and every statement the caller runs on the returned connection, runs here and never in the engine. A
# statement's RLIMIT_AS window is this process's own, so no thread or child of the engine ever meets it, and a
# statement that exhausts the address space (an allocation, or the main thread's stack failing to grow: SIGSEGV)
# ends only this process, which the engine reads as a refusal. Messages are a 4-byte length and ASCII JSON.
SCHEMA_LOADER = r'''
import base64, json, os, resource, sqlite3, sys, time

PAGE = os.sysconf("SC_PAGE_SIZE")


class SqlMemoryLimit(sqlite3.OperationalError):
    pass


def read(size):
    data = bytearray()
    while len(data) < size:
        chunk = os.read(0, size - len(data))
        if not chunk:
            os._exit(0)  # the engine closed the connection
        data += chunk
    return bytes(data)


def receive():
    return json.loads(read(int.from_bytes(read(4), "big")))


def send(message):
    data = json.dumps(message).encode("ascii")
    view = memoryview(len(data).to_bytes(4, "big") + data)
    while view:
        view = view[os.write(1, view):]


def memory():
    try:
        fd = os.open("/proc/self/statm", os.O_RDONLY | os.O_CLOEXEC)
        try:
            size, resident = (int(field) * PAGE for field in os.read(fd, 128).split()[:2])
        finally:
            os.close(fd)
        return resident, size
    except (OSError, ValueError):
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak * (1 if sys.platform == "darwin" else 1024), None


def status(key):
    try:
        with open("/proc/self/status", encoding="ascii") as stream:
            return next(int(line.split()[1]) for line in stream if line.startswith(key))
    except (OSError, StopIteration, ValueError):
        return None


def wire(value):
    return {"b": base64.b64encode(value).decode("ascii")} if isinstance(value, bytes) else value


def unwire(value):
    return base64.b64decode(value["b"]) if isinstance(value, dict) else value


setup = receive()
# autocommit, as executescript; no statement cache: a prepared statement is freed when its cursor closes, so programs
# cannot pile up across statements (recheck-upgrade-3 N1: 50 statements of a 0.9 MB schema held 1.4 GB)
conn = sqlite3.connect(":memory:", isolation_level=None, cached_statements=0)
conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, setup["value"])
conn.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, setup["statement"])
conn.setlimit(sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, setup["like"])  # a LIKE/GLOB match runs inside one opcode
for pragma in ("temp_store = MEMORY", "main.max_page_count = %d" % setup["pages"], "temp.max_page_count = %d" % setup["pages"]):
    conn.execute("PRAGMA " + pragma).fetchall()  # before the authorizer, which refuses every other PRAGMA
if hasattr(conn, "enable_load_extension"):
    conn.enable_load_extension(False)
PRAGMAS, FUNCTIONS = frozenset(setup["pragmas"]), frozenset(setup["functions"])
MODULE_PRAGMAS, MODULES, STEP = frozenset(setup["module_pragmas"]), frozenset(setup["modules"]), setup["step"]
TABLE_ACTIONS = {sqlite3.SQLITE_READ, sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_DROP_VTABLE}
refused, module_tables = [], set()
state = {"running": False, "uses_module": False, "work": 0, "deadline": 0.0, "resident": 0, "grown": 0, "bounds": None}


def authorize(action, first, second, database, trigger):
    if not state["running"]:  # the statement being prepared: does it use a virtual table of an allowed module?
        if action == sqlite3.SQLITE_CREATE_VTABLE and (second or "").casefold() in MODULES:
            module_tables.add((first or "").casefold())
        if (first or "").casefold() in module_tables and (action in TABLE_ACTIONS or action == sqlite3.SQLITE_CREATE_VTABLE):
            state["uses_module"] = True
    if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
        refused.append("ATTACH or VACUUM" if action == sqlite3.SQLITE_ATTACH else "DETACH")
    elif action == sqlite3.SQLITE_PRAGMA and (first or "").casefold() not in PRAGMAS and not (
            state["running"] and state["uses_module"] and second is None and database == "main"
            and (first or "").casefold() in MODULE_PRAGMAS):
        refused.append("PRAGMA %s" % first)
    elif action == sqlite3.SQLITE_FUNCTION and (second or "").casefold() in FUNCTIONS:
        refused.append("function %s" % second)
    else:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def start(bounds):  # a fresh budget: one target script, or one statement of the caller
    state.update(bounds=bounds, work=0, deadline=time.monotonic() + bounds["time"], resident=memory()[0], grown=0)


def progress():
    bounds = state["bounds"]
    try:
        state["work"] += STEP
        state["grown"] = max(state["grown"], memory()[0] - state["resident"])
        reason = ("work limit" if state["work"] > bounds["work"] else "time limit" if time.monotonic() > state["deadline"]
                  else "memory limit" if state["grown"] > bounds["memory"] else None)
    except MemoryError:
        reason = "memory limit"
    if reason:
        refused.append(reason)
        return 1
    return 0


def started(_statement):  # SQLite traces a statement when it starts running, after it was prepared and authorized
    state["running"] = True


def bounded(call, *args):
    """``call`` with this process's RLIMIT_AS soft limit lowered to its size now + the headroom (restored after)."""
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    size = memory()[1]
    bound = None if size is None else size + state["bounds"]["headroom"]
    for limit in (soft, hard):
        if bound is not None and limit != resource.RLIM_INFINITY:
            bound = min(bound, limit)
    try:
        if bound is not None:
            resource.setrlimit(resource.RLIMIT_AS, (bound, hard))
        try:
            return call(*args)
        finally:
            if bound is not None:
                resource.setrlimit(resource.RLIMIT_AS, (soft, hard))
    except MemoryError:  # SQLite's SQLITE_NOMEM, or Python's own allocation, past the bound
        raise SqlMemoryLimit("memory limit: an allocation passed the address-space bound") from None


def grown():
    """Refuse once the measured resident growth since the budget started passes its bound (checked after every
    statement too: one that runs fewer than STEP instructions never reaches the progress handler)."""
    state["grown"] = max(state["grown"], memory()[0] - state["resident"])
    if state["grown"] > state["bounds"]["memory"]:
        refused.append("memory limit")
        raise SqlMemoryLimit("memory limit: the measured growth passed its bound")


def in_time():
    """Refuse once the budget's work or deadline has passed, checked after every statement too (recheck-upgrade-4 R1):
    the progress handler runs only once a statement has run STEP instructions, so a script of short statements, or one
    long opcode (a LIKE, instr or replace over 1 MB values), never reaches it."""
    reason = ("work limit" if state["work"] > state["bounds"]["work"] else "time limit" if time.monotonic() > state["deadline"]
              else None)
    if reason:
        refused.append(reason)
        raise sqlite3.OperationalError(f"interrupted: the {reason} was reached")


def failure(error):
    if isinstance(error, MemoryError):
        error = SqlMemoryLimit("memory limit: an allocation passed the address-space bound")
    return {"error": {"class": type(error).__name__, "message": str(error),
                      "errorname": getattr(error, "sqlite_errorname", None), "errorcode": getattr(error, "sqlite_errorcode", None)},
            "refused": sorted(set(refused)), "grown": state["grown"]}


conn.set_authorizer(authorize)
conn.set_progress_handler(progress, STEP)
conn.set_trace_callback(started)
try:
    with open("/proc/self/clear_refs", "w", encoding="ascii") as stream:
        stream.write("5")  # VmHWM restarts here: the peak growth reported on close is this loader's own
except OSError:
    pass
base = status("VmRSS:")
size = memory()[1]
if size is not None:  # the whole life of the loader: no sum of statements or scripts passes this
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    cap = size + setup["lifetime"]
    cap = cap if hard == resource.RLIM_INFINITY else min(cap, hard)
    resource.setrlimit(resource.RLIMIT_AS, (cap if soft == resource.RLIM_INFINITY else min(cap, soft), cap))
for which in (resource.RLIMIT_CORE, resource.RLIMIT_FSIZE):
    resource.setrlimit(which, (0, 0))  # a crash leaves no core file, and no statement writes a file
send({})
current, loaded = {"token": 0, "cursor": None}, False
while True:
    message = receive()
    op = message["op"]
    try:
        if op == "script":  # one target script: its statements in order, each to its first row; the first failure stops it
            refused.clear()
            start(message["bounds"])
            reply = {}
            for statement in message["statements"]:
                state["running"] = state["uses_module"] = False
                try:
                    bounded(conn.execute, statement).close()  # to its first row; rows are never read
                    grown()  # the growth of the whole script so far
                    in_time()  # and its work and time so far
                except Exception as error:
                    reply = failure(error)
                    break
        elif op == "execute":  # a statement of the caller: no module allowance, a budget of its own
            if not loaded:  # the load is over: the caller's statements are never traced as running script statements
                conn.set_trace_callback(None)
                loaded = True
            state["running"] = state["uses_module"] = False
            if current["cursor"] is not None:
                current["cursor"].close()
                current["cursor"] = None
            refused.clear()
            start(message["bounds"])
            params = ({key: unwire(value) for key, value in message["params"].items()} if message["named"]
                      else tuple(unwire(value) for value in message["params"]))
            try:
                cursor = bounded(conn.execute, message["sql"], params)
                try:
                    grown()
                    in_time()
                except sqlite3.OperationalError:
                    cursor.close()
                    raise
            except Exception as error:
                reply = failure(error)
            else:
                current["token"] += 1
                current["cursor"] = cursor
                reply = {"token": current["token"], "rowcount": cursor.rowcount, "lastrowid": cursor.lastrowid,
                         "description": None if cursor.description is None else [column[0] for column in cursor.description]}
        elif op == "fetch":  # the next rows of the caller's current cursor
            cursor = current["cursor"] if message["token"] == current["token"] else None
            if cursor is None:
                reply = failure(sqlite3.ProgrammingError("Cannot operate on a closed cursor."))
            else:
                rows, size, more = [], 0, True
                try:
                    while len(rows) < message["size"] and size < setup["fetch_bytes"]:
                        row = bounded(cursor.fetchone)
                        if row is None:
                            more = False
                            break
                        rows.append([wire(value) for value in row])
                        size += sum(len(value) for value in row if isinstance(value, (str, bytes)))
                    reply = {"rows": rows, "more": more}
                except Exception as error:
                    reply = failure(error)
        elif op == "close":
            peak = status("VmHWM:")
            send({"growth_kib": None if peak is None or base is None else peak - base})
            os._exit(0)
        else:
            reply = failure(sqlite3.InterfaceError("unknown loader request"))
    except MemoryError as error:
        reply = failure(error)
    send(reply)
'''


def _schema_problem(rel, reply, bounds):
    """The problem of a script the loader stopped: ``reply`` is its error answer, or ``{"stopped": reason, ...}``.

    Every form a resource exhaustion takes on some platform (Python's MemoryError, SQLITE_NOMEM by name or code,
    an "out of memory" message, the loader process killed or ended while the script ran) is the refusal
    ``memory limit``; a value, statement, LIKE/GLOB pattern or database past its bound (SQLITE_TOOBIG, SQLITE_FULL,
    DataError, "pattern too complex") is ``size limit``; a loader that gave no answer in time is ``time limit``. Only
    an ordinary SQL error is a ``schema-error``.
    """
    error, refused = reply["error"], list(reply.get("refused", ()))
    name, code, message = error.get("errorname") or "", error.get("errorcode"), error["message"] or error["class"]
    if reply.get("stopped"):
        refused.append(reply["stopped"])
    elif (error["class"] in ("SqlMemoryLimit", "MemoryError") or name == "SQLITE_NOMEM"
          or (isinstance(code, int) and code & 0xFF == 7) or "out of memory" in message.casefold()):
        refused.append("memory limit")
    elif (name in ("SQLITE_TOOBIG", "SQLITE_FULL") or error["class"] == "DataError"
          or (isinstance(code, int) and code & 0xFF in (13, 18)) or "pattern too complex" in message):
        refused.append("size limit")  # "LIKE or GLOB pattern too complex": past SQL_LIKE_PATTERN_LIMIT
    detail = message
    if "memory limit" in refused or reply.get("stopped"):
        grown = f"measured growth {reply['grown'] >> 20} MiB; " if "grown" in reply else ""
        detail += f" ({grown}bounds {bounds['memory'] >> 20} MiB resident, {bounds['headroom'] >> 20} MiB address space)"
    return {"path": rel, "kind": "unsafe-schema-sql" if refused else "schema-error", "refused": sorted(set(refused)),
            "error": _redact(detail, 200)}


class _LoaderStopped(Exception):
    """The loader process ended or gave no answer in time; ``reason`` is the refusal it stands for."""

    def __init__(self, reason, detail):
        super().__init__(detail)
        self.reason = reason


class _SqlSplitLimit(Exception):
    def __init__(self, reason):
        super().__init__(f"schema statement splitting reached its {reason}")
        self.reason = reason


_SQL_ERRORS = {name: getattr(sqlite3, name) for name in ("Error", "DatabaseError", "OperationalError", "ProgrammingError",
                                                         "IntegrityError", "DataError", "NotSupportedError", "InterfaceError",
                                                         "InternalError", "Warning")}
_SQL_ERRORS.update(SqlMemoryLimit=SqlMemoryLimit, ValueError=ValueError, OverflowError=OverflowError, TypeError=TypeError)


def _sql_error(info):
    """The exception the loader reported, as the same sqlite3 class (``sqlite_errorname``/``errorcode`` kept)."""
    error = _SQL_ERRORS.get(info["class"], sqlite3.OperationalError)(info["message"])
    if isinstance(error, sqlite3.Error):
        error.sqlite_errorname, error.sqlite_errorcode = info["errorname"], info["errorcode"]
    return error


def _wire(value):
    if isinstance(value, (bytearray, memoryview)):
        value = bytes(value)
    if isinstance(value, bytes):
        return {"b": base64.b64encode(value).decode("ascii")}
    if value is None or isinstance(value, (int, float, str)):
        return value
    raise sqlite3.ProgrammingError(f"Error binding parameter: type '{type(value).__name__}' is not supported")


def _unwire(value):
    return base64.b64decode(value["b"]) if isinstance(value, dict) else value


def _sql_bounds():
    """The per-script (and per caller statement) bounds, read each time they apply."""
    return {"work": SQL_WORK_LIMIT, "time": SQL_TIME_LIMIT_S, "memory": SQL_MEMORY_LIMIT, "headroom": SQL_ADDRESS_HEADROOM}


def _end_loader(process):
    for stream in (process.stdin, process.stdout):
        with contextlib.suppress(OSError):
            stream.close()
    if process.poll() is None:
        with contextlib.suppress(OSError):
            process.kill()
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=10)


class _LoaderCursor:
    """The rows of one statement the caller ran on a ``schema_memory`` connection, read from the loader in batches."""

    arraysize = 1

    def __init__(self, connection, reply):
        self._connection, self._token = connection, reply["token"]
        names = reply["description"]
        self.description = None if names is None else tuple((name, None, None, None, None, None, None) for name in names)
        self.rowcount, self.lastrowid = reply["rowcount"], reply["lastrowid"]
        self._rows, self._more = collections.deque(), names is not None  # only a statement with columns returns rows

    def _pull(self, size):
        while self._more and len(self._rows) < size:
            reply = self._connection._request({"op": "fetch", "token": self._token, "size": max(size - len(self._rows), 64)})
            self._rows.extend(tuple(_unwire(value) for value in row) for row in reply["rows"])
            self._more = reply["more"]

    def fetchone(self):
        self._pull(1)
        return self._rows.popleft() if self._rows else None

    def fetchmany(self, size=None):
        size = self.arraysize if size is None else size
        self._pull(size)
        return [self._rows.popleft() for _ in range(min(size, len(self._rows)))]

    def fetchall(self):
        out = []
        while self._rows or self._more:
            self._pull(256)
            out.extend(self._rows)
            self._rows.clear()
        return out

    def __iter__(self):
        return self

    def __next__(self):
        row = self.fetchone()
        if row is None:
            raise StopIteration
        return row

    def close(self):
        self._rows.clear()
        self._more = False


class _LoaderConnection:
    """The connection ``schema_memory`` returns: its database lives in a loader process of its own (``SCHEMA_LOADER``).

    ``execute`` runs a statement there under the loader's bounds, from its own start, and returns a cursor
    (``fetchone``, ``fetchmany``, ``fetchall``, iteration); one cursor is open at a time, so a new ``execute``
    closes the previous one. Errors keep their sqlite3 class. A memory bound, or the loader process dying while
    the statement runs, raises ``SqlMemoryLimit``; once the loader has stopped, every later statement does.
    ``close`` ends the loader and records its measured peak growth in ``peak_growth_kib`` (None where unmeasured).
    """

    def __init__(self):
        self.stopped = self.stop_reason = self.peak_growth_kib = self._process = None
        self._closed = False
        try:
            if not sys.executable:
                raise OSError(0, "no Python interpreter to start")
            self._process = self._spawn()
        except OSError as error:
            self.stopped, self.stop_reason = f"the schema loader process could not start ({error.strerror or error})", "loader unavailable"
            return
        self._end = weakref.finalize(self, _end_loader, self._process)
        self._poll = select.poll()
        self._poll.register(self._process.stdout.fileno(), select.POLLIN)
        try:
            self._call({"value": SQL_VALUE_LIMIT, "statement": SQL_STATEMENT_LIMIT, "like": SQL_LIKE_PATTERN_LIMIT,
                        "pages": SQL_PAGE_LIMIT, "step": SQL_PROGRESS_STEP, "fetch_bytes": SQL_FETCH_BYTES,
                        "lifetime": SQL_LOADER_ADDRESS,
                        "pragmas": sorted(SQL_PRAGMAS_ALLOWED),
                        "functions": sorted(SQL_FUNCTIONS_REFUSED), "module_pragmas": sorted(SQL_MODULE_PRAGMAS),
                        "modules": sorted(SQL_MODULES)})
        except _LoaderStopped as stop:
            self.stopped, self.stop_reason = f"the schema loader process did not start: {stop}", "loader unavailable"

    @staticmethod
    def _spawn():
        env = {key: os.environ[key] for key in ("PATH", "LD_LIBRARY_PATH") if key in os.environ}
        for attempt in range(3):  # a busy host can refuse a fork for a moment
            try:
                return subprocess.Popen([sys.executable, "-I", "-S", "-B", "-c", SCHEMA_LOADER], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd="/", env=env, bufsize=0)
            except OSError as error:
                if error.errno not in (errno.EAGAIN, errno.ENOMEM) or attempt == 2:
                    raise
                time.sleep(0.2 * (attempt + 1))
        raise AssertionError("unreachable")

    def _read(self, size, deadline, timeout):
        data, fd = bytearray(), self._process.stdout.fileno()
        while len(data) < size:
            left = deadline - time.monotonic()
            if left <= 0:
                raise _LoaderStopped("time limit", f"the schema loader gave no answer within {timeout:g} s and was stopped")
            if self._poll.poll(left * 1000):
                chunk = os.read(fd, min(size - len(data), 1 << 20))
                if not chunk:
                    raise _LoaderStopped("memory limit", "")
                data += chunk
        return bytes(data)

    def _call(self, message, timeout=None):
        """One answer of the loader, awaited ``timeout`` seconds (its start-up and close: ``SQL_LOADER_TIMEOUT_S``);
        a loader that gives none in time is stopped (recheck-upgrade-4 R1: one long opcode never reaches its own checks)."""
        if self.stopped:
            raise _LoaderStopped(self.stop_reason, self.stopped)
        data = json.dumps(message).encode("ascii")
        timeout = SQL_LOADER_TIMEOUT_S if timeout is None else timeout
        deadline = time.monotonic() + timeout
        try:
            try:
                view = memoryview(len(data).to_bytes(4, "big") + data)
                while view:
                    view = view[os.write(self._process.stdin.fileno(), view):]
                size = int.from_bytes(self._read(4, deadline, timeout), "big")
                if size > SQL_LOADER_FRAME:
                    raise _LoaderStopped("size limit", f"the schema loader answered {size} bytes, past {SQL_LOADER_FRAME >> 20} MiB")
                return json.loads(self._read(size, deadline, timeout))
            except OSError:  # the loader is gone (a broken pipe)
                raise _LoaderStopped("memory limit", "") from None
        except _LoaderStopped as stop:
            _end_loader(self._process)
            detail = str(stop)
            if not detail:
                code = self._process.returncode
                try:
                    how = f"was killed by {signal.Signals(-code).name}" if code is not None and code < 0 else f"exited with status {code}"
                except ValueError:
                    how = f"was killed by signal {-code}"
                detail = f"the schema loader process {how} while the statement ran"
            self.stopped, self.stop_reason = detail, stop.reason
            raise _LoaderStopped(stop.reason, detail) from None

    def _request(self, message, *, deadline=None):
        """One request of the caller: an error the loader reports is raised as its sqlite3 class."""
        if self._closed:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
        time_limit = message.get("bounds", {}).get("time", SQL_TIME_LIMIT_S)
        shared_bound = False
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("SQL query checks reached their shared time bound")
            shared_bound = remaining <= time_limit
            time_limit = message["bounds"]["time"] = min(time_limit, remaining)
        try:
            reply = self._call(message, max(time_limit, 0.0) + SQL_LOADER_MARGIN_S)
        except _LoaderStopped as stop:
            if stop.reason != "time limit":
                raise SqlMemoryLimit(f"memory limit: {stop}") from None
            if deadline is not None and (shared_bound or time.monotonic() >= deadline):
                raise TimeoutError("SQL query checks reached their shared time bound") from None
            raise sqlite3.OperationalError(f"interrupted: {stop}") from None
        if "error" in reply:
            if (deadline is not None and "time limit" in reply.get("refused", ())
                    and (shared_bound or time.monotonic() >= deadline)):
                raise TimeoutError("SQL query checks reached their shared time bound")
            raise _sql_error(reply["error"])
        return reply

    def _script(self, rel, text, budget=None):
        """Load one target script within ``budget`` seconds (at most ``SQL_TIME_LIMIT_S``); None, or the problem that
        stopped it (the shape ``schema_memory`` documents)."""
        bounds = _sql_bounds()
        if budget is not None:
            bounds["time"] = min(bounds["time"], budget)
        deadline = time.monotonic() + bounds["time"]
        try:
            statements = list(_sql_statements(text, deadline))
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _SqlSplitLimit("time limit")
            loader_bounds = {**bounds, "time": remaining}
            reply = self._call({"op": "script", "statements": statements, "bounds": loader_bounds},
                               remaining + SQL_LOADER_MARGIN_S)
        except (_LoaderStopped, _SqlSplitLimit) as stop:
            return _schema_problem(rel, {"stopped": stop.reason, "error": {"class": "", "message": str(stop)}}, bounds)
        return _schema_problem(rel, reply, bounds) if "error" in reply else None

    def execute(self, sql, parameters=(), /):
        return self._execute(sql, parameters)

    def _execute(self, sql, parameters, *, deadline=None):
        if not isinstance(sql, str):
            raise TypeError(f"execute() argument 1 must be str, not {type(sql).__name__}")
        sql.encode("utf-8")  # a str SQLite cannot take raises here, as in sqlite3 itself
        named = isinstance(parameters, dict)
        params = {str(key): _wire(value) for key, value in parameters.items()} if named else [_wire(value) for value in parameters]
        return _LoaderCursor(self, self._request({"op": "execute", "sql": sql, "named": named, "params": params,
                                                  "bounds": _sql_bounds()}, deadline=deadline))

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self._process is None:
            return
        if not self.stopped:
            with contextlib.suppress(_LoaderStopped):
                self.peak_growth_kib = self._call({"op": "close"}).get("growth_kib")
        self._end()


def schema_memory(root, schemas):
    """Load schema files into a fresh ``:memory:`` SQLite database that no statement can use to reach a file.

    The database lives in a loader process of its own (``SCHEMA_LOADER``, started with ``-I -S -B``, no core
    file, no file writes): the engine's own address-space limit is never changed, and a statement that exhausts
    the loader's (an allocation, or its stack unable to grow: SIGSEGV) ends only the loader, which is reported
    as a refusal (``memory limit``) and never ends the engine. An authorizer denies ATTACH/VACUUM, DETACH,
    load_extension and PRAGMA outside ``SQL_PRAGMAS_ALLOWED``; the attached-database limit is 0 and extension
    loading stays off. Memory and time are bounded too: one value or row at most ``SQL_VALUE_LIMIT`` bytes, one
    statement ``SQL_STATEMENT_LIMIT``, one LIKE/GLOB pattern ``SQL_LIKE_PATTERN_LIMIT``, the main and temp databases
    ``SQL_PAGE_LIMIT`` pages each (temp kept in memory), and each script ``SQL_WORK_LIMIT`` instructions,
    ``SQL_TIME_LIMIT_S`` seconds and ``SQL_MEMORY_LIMIT`` bytes of the loader's measured resident growth (the
    progress handler runs every ``SQL_PROGRESS_STEP`` instructions, and the growth, work and time are checked again
    after every statement); statement splitting shares those time bounds and caps repeated SQLite completeness checks
    at ``SQL_SPLIT_SCAN_LIMIT`` cumulative characters (``work limit``). All scripts of one call together get
    ``SQL_SCRIPTS_TIME_S`` seconds (the scripts after
    that are not loaded: ``time limit``); every statement runs under an address-space limit (the loader's size +
    ``SQL_ADDRESS_HEADROOM``), so the sorter and the DISTINCT, UNION and recursive tables SQLite keeps in memory
    stay bounded too. The loader keeps no statement cache (a prepared statement is freed when its cursor closes)
    and its whole address space is capped at its size once started + ``SQL_LOADER_ADDRESS``, so statements cannot
    pile up past the per-statement bounds; a loader that gives no answer to a script or statement within its time
    bound + ``SQL_LOADER_MARGIN_S`` (one long opcode never reaches the loader's own checks) is stopped
    (``time limit``).
    A statement runs to its first result row and its rows are never read: a schema needs only the statements'
    effects (a DML statement with RETURNING makes all its changes in that first step), and reading rows is what
    let a SELECT in a schema file hold gigabytes. Returns ``(connection, problems)``: one problem per schema that
    did not load, ``kind`` ``unsafe-schema-sql`` (a statement was refused or a bound was reached; the script
    stops there; once the loader has stopped, every later schema is not loaded either) or ``schema-error``.
    The caller closes the connection (``_LoaderConnection``); its own statements on it get the same bounds,
    per statement.
    """
    connection = _LoaderConnection()
    problems = []
    deadline = time.monotonic() + SQL_SCRIPTS_TIME_S
    for rel in schemas:
        if connection.stopped:
            problems.append({"path": rel, "kind": "unsafe-schema-sql", "refused": [connection.stop_reason],
                             "error": _redact(f"not loaded: {connection.stopped}", 200)})
            continue
        if time.monotonic() >= deadline:  # recheck-upgrade-4 R1: k scripts never multiply the per-script bound
            problems.append({"path": rel, "kind": "unsafe-schema-sql", "refused": ["time limit"],
                             "error": f"not loaded: the schema scripts together reached their time bound ({SQL_SCRIPTS_TIME_S:g} s)"})
            continue
        text = read_text(root, rel) or ""
        problem = connection._script(rel, text, deadline - time.monotonic())
        if problem:
            problems.append(problem)
    return connection, problems


def _sql_has_content(text):
    """Skip leading empty statements and complete comments, including a final line comment."""
    start = 0
    while start < len(text):
        if text[start] == ";" or text[start].isspace():
            start += 1
        elif text.startswith("--", start):
            end = text.find("\n", start + 2)
            if end < 0:
                return False
            start = end + 1
        elif text.startswith("/*", start):
            end = text.find("*/", start + 2)
            if end < 0:
                return True  # preserve an incomplete statement for SQLite to classify
            start = end + 2
        else:
            return True
    return False


def _sql_statements(script, deadline):
    """Keep SQLite's boundaries and comments, with bounded total work even for incomplete prefixes."""
    text, start, scanned = script + ";", 0, 0
    for match in re.finditer(";", text):
        if time.monotonic() >= deadline:
            raise _SqlSplitLimit("time limit")
        end = match.end()
        scanned += end - start
        if scanned > SQL_SPLIT_SCAN_LIMIT:
            raise _SqlSplitLimit("work limit")
        statement = text[start:end]
        if sqlite3.complete_statement(statement):
            if _sql_has_content(statement):
                yield statement
            start = end
    tail = text[start:]
    if _sql_has_content(tail):
        yield tail  # an incomplete last statement: SQLite reports it


def sql_fingerprint(query, error):
    """Line-independent identity of a failing SQL literal: whitespace-normalised statement + error class.

    The query-error finding's symbol (and so its ``key``) is built from it together with the
    file, so moving an unrelated broken literal never reads as a new defect, while a different
    statement, or the same one failing with a different error class, does."""
    statement = " ".join(query.split()).rstrip(";").rstrip()
    return sha({"statement": statement, "error_class": type(error).__name__})[:16]


def explain_query(root, schemas, query):
    """EXPLAIN one query against the declared schema in a fresh in-memory database; None or the error text."""
    memory, problems = schema_memory(root, schemas)
    try:
        if problems:
            return _redact(f"schema {problems[0]['path']} did not load ({problems[0]['kind']}): {problems[0]['error']}", 200)
        memory.execute("EXPLAIN " + query, _bindings(query))
        return None
    except (sqlite3.Error, ValueError) as error:
        return _redact(str(error), 200)
    finally:
        memory.close()


def sql_queries(root, files, *, tests_dir=None):
    """SQL string literals in Python sources: [(path, line, query)]."""
    out = []
    for rel, (_, tree) in _python_modules(root, files, exclude=tests_dir).items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) <= 4000 and SQL_START.match(node.value):
                out.append((rel, node.lineno, node.value))
    return out


def detect_database(root, files=None, manifest=None, *, tests_dir=None, extra_queries=()):
    """Load schema, EXPLAIN SQL literals within a shared time bound, and check DB files read-only."""
    root, manifest = pathlib.Path(root).resolve(), manifest or {}
    files = list_files(root) if files is None else files
    schemas = manifest.get("database", {}).get("schema")
    if schemas is None:
        schemas = [f for f in files if f.endswith(".sql") and re.search(r"\bCREATE\s+TABLE\b", read_text(root, f) or "", re.I)]
    queries = sql_queries(root, files, tests_dir=tests_dir) + list(extra_queries)
    databases = [f for f in files if f.endswith((".db", ".sqlite", ".sqlite3"))]
    if not schemas and not queries and not databases:
        return _report("database", "not-configured", reason="no schema, SQL literals or database files", method="sqlite-in-memory")
    out = []
    queries_checked = 0
    memory, problems = schema_memory(root, schemas)
    try:
        for row in problems:
            evidence = {"error": row["error"]} if row["kind"] == "schema-error" else {"refused": row["refused"], "error": row["error"]}
            out.append(finding("database", row["kind"], row["path"], None, row["path"], evidence, "high"))
        if schemas:
            query_deadline = time.monotonic() + SQL_SCRIPTS_TIME_S
            for rel, line, query in queries:
                if time.monotonic() >= query_deadline:
                    break
                try:
                    memory._execute("EXPLAIN " + query, _bindings(query), deadline=query_deadline)
                except TimeoutError:
                    break
                except (sqlite3.Error, ValueError) as error:
                    out.append(finding("database", "query-error", rel, line, f"sql:{sql_fingerprint(query, error)}",
                                       {"error": _redact(str(error), 200), "error_class": type(error).__name__,
                                        "query_sha256": sha(query)}, "high"))
                queries_checked += 1
    finally:
        memory.close()
    for rel in databases:
        path = _inside(root, rel)
        try:
            # immutable=1: a mode=ro open of a WAL database would create or rewrite its -shm beside it
            conn = sqlite3.connect(f"file:{urllib.parse.quote(str(path))}?mode=ro&immutable=1", uri=True)
            try:
                status = conn.execute("PRAGMA quick_check").fetchone()[0]
            finally:
                conn.close()
        except sqlite3.Error as error:
            status = str(error)
        if status != "ok":
            out.append(finding("database", "database-integrity", rel, None, rel, {"result": _redact(str(status), 200)}, "critical"))
    status = "ran" if schemas or databases else "partial"
    reason = None if schemas else "no schema declared; SQL literals were not checked"
    counts = {"schemas": len(schemas), "queries": len(queries) if schemas else 0, "databases": len(databases)}
    if schemas and queries_checked < len(queries):
        status = "partial"
        reason = f"SQL literal checks reached their shared time bound ({SQL_SCRIPTS_TIME_S:g} s)"
        counts["queries_checked"] = queries_checked
    return _report("database", status, out, reason=reason, method="sqlite-in-memory EXPLAIN + read-only quick_check", extra=counts)


# --------------------------------------------------------------------------- media

def detect_media(root, files=None, *, ffprobe="auto", timeout=20):
    """Magic-byte signatures always; decoding via ffprobe when available, otherwise reported as skipped."""
    root = pathlib.Path(root).resolve()
    files = list_files(root) if files is None else files
    media = [f for f in files if pathlib.PurePosixPath(f).suffix.lower() in MEDIA_SIGNATURES][:200]
    if not media:
        return _report("media", "ran", reason="no media files", method="magic-bytes", extra={"decode_checked": 0})
    probe = shutil.which("ffprobe") if ffprobe == "auto" else ffprobe
    out, decoded = [], 0
    for rel in media:
        path = _inside(root, rel)
        suffix = pathlib.PurePosixPath(rel).suffix.lower()
        with path.open("rb") as stream:
            head = stream.read(16)
        signatures = MEDIA_SIGNATURES[suffix]
        ok = (head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free")) if not signatures else any(head.startswith(s) for s in signatures)
        if suffix == ".wav":
            ok = ok and head[8:12] == b"WAVE"
        if suffix == ".webp":
            ok = ok and head[8:12] == b"WEBP"
        if not ok:
            out.append(finding("media", "media-signature-mismatch", rel, None, rel, {"suffix": suffix, "bytes": path.stat().st_size}, "medium"))
        if probe:
            try:
                done = subprocess.run([probe, "-v", "error", "-show_entries", "format=format_name,duration", "-of", "json", str(path)],
                                      stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, check=False)
                error = done.stderr.decode("utf-8", "replace").strip()
                decoded += 1
                if done.returncode != 0 or error:
                    out.append(finding("media", "broken-media", rel, None, rel, {"ffprobe_exit": done.returncode, "error": _redact(error, 200)}, "high"))
            except (OSError, subprocess.TimeoutExpired) as error:
                out.append(finding("media", "broken-media", rel, None, rel, {"ffprobe_exit": None, "error": type(error).__name__}, "high"))
    if not probe:
        return _report("media", "partial", out, reason="ffprobe not available: decoding was skipped; only magic-byte signatures were checked",
                       method="magic-bytes", extra={"decode_checked": 0})
    return _report("media", "ran", out, method="magic-bytes+ffprobe", extra={"decode_checked": decoded})


# --------------------------------------------------------------------------- sandboxed execution

DRIVER = r'''
import ipaddress, json, os, socket, sys, threading, traceback

REFUSED = "network access outside loopback refused by the GAIE healing guard"


def _loopback(family, address):
    if family == getattr(socket, "AF_UNIX", object()):
        return True
    host = address[0] if isinstance(address, tuple) else address
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode("ascii", "replace")
    host = str(host)
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        return False


def _guard():
    connect, connect_ex, sendto, getaddrinfo = socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto, socket.getaddrinfo
    sendmsg = socket.socket.sendmsg

    def guarded_connect(self, address):
        if not _loopback(self.family, address):
            raise PermissionError(REFUSED)
        return connect(self, address)

    def guarded_connect_ex(self, address):
        if not _loopback(self.family, address):
            raise PermissionError(REFUSED)
        return connect_ex(self, address)

    def guarded_sendto(self, data, *rest):
        if rest and not _loopback(self.family, rest[-1]):
            raise PermissionError(REFUSED)
        return sendto(self, data, *rest)

    def guarded_sendmsg(self, buffers, *rest):
        if len(rest) >= 3 and rest[2] is not None and not _loopback(self.family, rest[2]):
            raise PermissionError(REFUSED)
        return sendmsg(self, buffers, *rest)

    def guarded_getaddrinfo(host, *args, **kwargs):
        if host is not None and not _loopback(socket.AF_INET, (host, 0)):
            raise PermissionError(REFUSED)
        return getaddrinfo(host, *args, **kwargs)

    socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto = guarded_connect, guarded_connect_ex, guarded_sendto
    socket.socket.sendmsg = guarded_sendmsg
    socket.getaddrinfo = guarded_getaddrinfo


def _tests(request, root):
    import unittest
    start = os.path.realpath(os.path.join(root, request["start"]))
    source_prefix, tests_prefix = root + os.sep, start + os.sep
    state = {"functions": None, "files": None, "busy": False}
    known = {}

    def relative(name):
        value = known.get(name)
        if value is None:
            real = os.path.realpath(name) if name and not name.startswith("<") else ""
            value = known[name] = os.path.relpath(real, root) if real.startswith(source_prefix) and not real.startswith(tests_prefix) else ""
        return value

    def tracer(frame, event, arg):
        functions = state["functions"]
        if event == "call" and functions is not None:
            code = frame.f_code
            rel = relative(code.co_filename)
            if rel and not code.co_name.startswith("<"):
                functions.add((rel, getattr(code, "co_qualname", code.co_name), code.co_firstlineno))
        return None

    def audit(event, args):
        files = state["files"]
        if files is None or state["busy"] or event != "open" or not args or not isinstance(args[0], (str, bytes, os.PathLike)):
            return
        state["busy"] = True
        try:
            rel = relative(os.path.abspath(os.fsdecode(args[0])))
            if rel:
                files.add(rel)
        finally:
            state["busy"] = False

    coverage = bool(request.get("coverage"))
    if coverage:
        sys.addaudithook(audit)
    outcomes, details, covered, order = {}, {}, {}, []

    def describe(err):
        kind, value, tb = err
        frames = []
        for frame in traceback.extract_tb(tb):
            real = os.path.realpath(frame.filename)
            if real.startswith(source_prefix):
                frames.append([os.path.relpath(real, root), frame.lineno, frame.name])
        return {"type": kind.__name__, "message": str(value)[:300], "frames": frames[-12:]}

    class Result(unittest.TestResult):
        def startTest(self, test):
            super().startTest(test)
            order.append(test.id())
            if coverage:
                state["functions"], state["files"] = set(), set()
                threading.settrace(tracer)
                sys.settrace(tracer)

        def stopTest(self, test):
            if coverage:
                sys.settrace(None)
                threading.settrace(None)
                covered[test.id()] = {"functions": sorted(list(item) for item in state["functions"]), "files": sorted(state["files"])}
                state["functions"] = state["files"] = None
            super().stopTest(test)

        def addSuccess(self, test):
            outcomes.setdefault(test.id(), "passed")

        def addFailure(self, test, err):
            outcomes[test.id()] = "failed"
            details[test.id()] = describe(err)

        def addError(self, test, err):
            outcomes[test.id()] = "error"
            details[test.id()] = describe(err)

        def addSkip(self, test, reason):
            outcomes[test.id()] = "skipped"

        def addExpectedFailure(self, test, err):
            outcomes[test.id()] = "expected-failure"

        def addUnexpectedSuccess(self, test):
            outcomes[test.id()] = "unexpected-success"

        def addSubTest(self, test, subtest, err):
            if err is not None:
                key = test.id()
                if outcomes.get(key) != "error":
                    outcomes[key] = "failed" if issubclass(err[0], test.failureException) else "error"
                details.setdefault(key, describe(err))

    loader = unittest.TestLoader()
    suite = loader.discover(start, pattern=request["pattern"], top_level_dir=start)
    flat = []

    def flatten(item):
        for test in item:
            if isinstance(test, unittest.TestSuite):
                flatten(test)
            else:
                flat.append(test)

    flatten(suite)
    if request.get("only") is not None:
        wanted = set(request["only"])
        flat = [test for test in flat if test.id() in wanted]
    unittest.TestSuite(flat).run(Result())
    return {"tests": outcomes, "order": order, "details": details, "coverage": covered,
            "loader_errors": [str(error)[:300] for error in loader.errors][:20]}


def _callable(request):
    import importlib
    target = importlib.import_module(request["module"])
    for part in request["function"].split("."):
        target = getattr(target, part)
    return target


def _memory(request, root):
    import gc, tracemalloc
    function, args, calls = _callable(request), request.get("args", []), request["calls"]
    for _ in range(max(1, calls // 10)):
        function(*args)
    gc.collect()
    tracemalloc.start(5)
    before = tracemalloc.take_snapshot()
    samples = []
    for _ in range(4):
        for _ in range(calls):
            function(*args)
        gc.collect()
        samples.append(tracemalloc.get_traced_memory()[0])
    after = tracemalloc.take_snapshot()
    top = []
    for stat in after.compare_to(before, "lineno")[:30]:
        real = os.path.realpath(stat.traceback[0].filename)
        if real.startswith(root + os.sep) and stat.size_diff > 0:
            top.append([os.path.relpath(real, root), stat.traceback[0].lineno, stat.size_diff, stat.count_diff])
    tracemalloc.stop()
    return {"samples_bytes": samples, "top": top[:5]}


def _timing(request, root):
    import statistics, time
    function, args, number = _callable(request), request.get("args", []), request["number"]
    for _ in range(number):
        function(*args)
    samples = []
    for _ in range(request["repeats"]):
        start = time.perf_counter()
        for _ in range(number):
            function(*args)
        samples.append((time.perf_counter() - start) * 1000.0 / number)
    return {"samples_ms": samples, "median_ms": statistics.median(samples)}


def _serve(request, root):
    import runpy
    script = os.path.join(root, request["script"])
    sys.path.insert(0, os.path.dirname(script))
    sys.argv = [script] + list(request["argv"])
    runpy.run_path(script, run_name="__main__")


REQUEST_LIMIT = 1024 * 1024


def _http(port, method, target, body, timeout):
    import base64, http.client
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        payload = None if body is None else json.dumps(body).encode("utf-8")
        connection.request(method, target, body=payload, headers={"Content-Type": "application/json"} if payload else {})
        response = connection.getresponse()
        data = response.read(REQUEST_LIMIT + 1)[:REQUEST_LIMIT]
        return {"status": response.status, "content_type": response.getheader("Content-Type", ""),
                "body": base64.b64encode(data).decode("ascii")}
    finally:
        connection.close()



def _probe_app(request, root):
    """Start the app as a child of this driver and send every request to it from here."""
    import signal, subprocess, time
    serve = {key: value for key, value in request.items() if key not in ("requests", "driver", "log")}
    serve["mode"] = "serve"
    with open(request["log"], "wb") as log:
        child = subprocess.Popen([sys.executable, "-s", "-B", "-c", request["driver"], json.dumps(serve, sort_keys=True)],
                                 cwd=root, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    ready, deadline = False, time.monotonic() + request["startup_timeout"]
    while not ready and time.monotonic() < deadline and child.poll() is None:
        try:
            _http(request["port"], "GET", request["ready_path"], None, 1)
            ready = True
        except OSError:
            time.sleep(0.05)
    responses = []
    if ready:
        for row in request["requests"]:
            try:
                responses.append(_http(request["port"], row["method"], row["target"], row.get("body"), 5))
            except OSError as error:
                responses.append({"error": type(error).__name__})
    exit_code = child.poll()
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(child.pid, sig)
        except OSError:
            pass
        try:
            child.wait(timeout=5)
            break
        except subprocess.TimeoutExpired:
            continue
    return {"ready": ready, "app_exit_code": None if ready else child.poll() if exit_code is None else exit_code,
            "responses": responses}


def _main():
    request = json.loads(sys.argv[1])
    root = os.path.realpath(request["root"])
    _guard()
    os.chdir(root)
    sys.path.insert(0, root)
    if request["mode"] == "serve":
        _serve(request, root)
        return
    result = {"tests": _tests, "memory": _memory, "timing": _timing, "probe": _probe_app}[request["mode"]](request, root)
    with open(request["out"], "w", encoding="utf-8") as stream:
        json.dump(result, stream, sort_keys=True)


_main()
'''


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def http_call(port, method, target, *, body=None, timeout=5):
    """One loopback HTTP request; returns (status, content_type, bytes)."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        payload = None if body is None else json.dumps(body).encode("utf-8")
        connection.request(method, target, body=payload, headers={"Content-Type": "application/json"} if payload else {})
        response = connection.getresponse()
        data = response.read(MAX_FILE_BYTES + 1)
        return response.status, response.getheader("Content-Type", ""), data[:MAX_FILE_BYTES]
    finally:
        connection.close()


def _stop(process):
    """Stop the child and everything left in its process group (servers a test may have spawned)."""
    if process.poll() is None:
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    with contextlib.suppress(OSError):
        os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=5)


ISOLATION_MODES = ("os", "process-only")
DEFAULT_ISOLATION = "os"  # a host without the governor's full sandbox refuses runtime runs
SANDBOX_MEMORY_MB = 4096
SANDBOX_NOFILE = 1024
SANDBOX_FILE_MB = 32  # largest file (and captured output) a run may write; beyond it the run crashes
RUN_MARKER = "GAIE_SANDBOX_RUN"  # process-only mode: marks every process of one run, for the final sweep


def _interpreter():
    """The interpreter file itself: /etc is hidden in the sandbox, so a link through
    /etc/alternatives would dangle there. A virtual environment keeps its own launcher."""
    return sys.executable if sys.prefix != sys.base_prefix else os.path.realpath(sys.executable)


def _tail(path, size):
    """The last ``size`` bytes of a file, without reading the rest of it."""
    with open(path, "rb") as handle:
        handle.seek(max(0, os.fstat(handle.fileno()).st_size - size))
        return handle.read(size)


def _output_limit():
    limit = SANDBOX_FILE_MB * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))


# Process-only mode: the driver runs under this reaper (recheck-security item 4). It makes itself a child
# subreaper (PR_SET_CHILD_SUBREAPER), so every descendant the run orphans, whatever its environment,
# session, process group or working directory, is re-parented to it; when the driver ends (or the run is
# stopped) it kills and reaps its children until none is left, then ends as the driver did (same exit code,
# or the same signal). Without the prctl it runs nothing (exit 125). The OS mode ends its pid namespace.
REAPER = r"""
import ctypes, os, signal, subprocess, sys, time
if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0) != 0:
    sys.stderr.write("reaper: PR_SET_CHILD_SUBREAPER refused; nothing run\n")
    sys.exit(125)
driver = subprocess.Popen(sys.argv[1:])
def stop(signum, frame):
    try:
        driver.kill()
    except OSError:
        pass
signal.signal(signal.SIGTERM, stop)
code = driver.wait()
me = str(os.getpid())
for _ in range(200):
    children = []
    for entry in os.listdir("/proc"):
        try:
            with open("/proc/" + entry + "/stat", "rb") as handle:
                if entry.isdigit() and handle.read().rsplit(b")", 1)[1].split()[1] == me.encode():
                    children.append(int(entry))
        except (OSError, IndexError):
            continue
    if not children:
        break
    for pid in children:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    while True:
        try:
            if os.waitpid(-1, os.WNOHANG)[0] == 0:
                break
        except ChildProcessError:
            break
    time.sleep(0.01)
if code < 0:  # end by the same signal (SIGKILL and SIGSTOP have no handler to reset)
    try:
        signal.signal(-code, signal.SIG_DFL)
    except (OSError, ValueError):
        pass
    os.kill(os.getpid(), -code)
    sys.exit(128 - code)
sys.exit(code)
"""


def _sweep(token):
    """Kill every process that still carries this run's marker, and every process that shares a session
    or process group with one of them, until none is left (process-only mode). Descendants that shed the
    marker as well (an empty environment, a session of their own) are the reaper's: see REAPER."""
    needle = f"\0{RUN_MARKER}={token}\0".encode()
    for _ in range(10):
        marked, groups = set(), {}
        for entry in os.listdir("/proc"):
            if not entry.isdigit() or int(entry) == os.getpid():
                continue
            try:
                with open(f"/proc/{entry}/stat", "rb") as handle:
                    fields = handle.read().rsplit(b")", 1)[1].split()
                groups[int(entry)] = (int(fields[2]), int(fields[3]))  # process group, session
                with open(f"/proc/{entry}/environ", "rb") as handle:
                    if needle in b"\0" + handle.read():
                        marked.add(int(entry))
            except (OSError, IndexError, ValueError):
                continue
        ours = {key for pid in marked if pid in groups for key in (("pgrp", groups[pid][0]), ("sid", groups[pid][1]))}
        own = (("pgrp", os.getpgrp()), ("sid", os.getsid(0)))
        ours.difference_update(own)  # never this process's own group or session
        found = marked | {pid for pid, (pgrp, sid) in groups.items() if ("pgrp", pgrp) in ours or ("sid", sid) in ours}
        found.discard(os.getpid())
        if not found:
            return
        for pid in found:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        time.sleep(0.05)


class Sandbox:
    """Run target code with a fixed driver (never a shell) in the governor's OS sandbox.

    ``isolation="os"`` (the default, ``DEFAULT_ISOLATION``): every run goes through
    ``governor.sandbox_run`` on its full tier (user, mount, pid and network namespaces;
    no capabilities; a private loopback; system directories read-only; the target
    directory read-only; one fresh writable directory per run that holds HOME, TMPDIR
    and the result; nothing else of the host visible) and its limits. The driver gets
    exactly ``env()``: PATH, private HOME/TMPDIR, fixed hash seed, no proxies, no user
    site-packages, no bytecode writes. Inside, the Python socket guard still refuses
    non-loopback addresses. Where the full tier cannot be built, a run returns
    ``status: "refused"`` and nothing is executed: there is no silent downgrade.

    ``isolation="process-only"`` is an explicit opt-in for hosts without the sandbox: an
    ordinary child process with the same scrubbed environment, the Python-level guard
    and timeouts, but no filesystem, network or pid isolation. Choosing it writes an
    allow record to the governor audit log in ``scratch`` (``governor-audit.jsonl``);
    every result carries ``isolation`` with the mode and tier actually used.
    """

    def __init__(self, scratch, *, timeout=60, isolation=None):
        mode = DEFAULT_ISOLATION if isolation is None else isolation
        _need(mode in ISOLATION_MODES, "sandbox isolation: 'os' or 'process-only'")
        self.scratch = pathlib.Path(scratch).resolve()
        self.scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.scratch, 0o700)
        for name in ("home", "tmp", "results"):
            (self.scratch / name).mkdir(parents=True, exist_ok=True, mode=0o700)
        self.timeout = _number(timeout, 1, 900, "sandbox timeout")
        self.counter = 0
        self.isolation = mode
        self.tiers = {}
        self.audit_log = None
        if mode == "process-only":
            governor.audit(self.scratch, {"decision": "allow", "engine": "self-healing", "action": "sandbox-process-only",
                                          "side_effect": "workspace-write",
                                          "reason": "explicit opt-in: target code runs without OS isolation"})
            self.audit_log = str(self.scratch / governor.AUDIT_FILE)

    def env(self, base=None):
        base = self.scratch if base is None else pathlib.Path(base)
        return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(base / "home"), "TMPDIR": str(base / "tmp"),
                "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1", "PYTHONSAFEPATH": "1",
                "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TZ": "UTC", "NO_PROXY": "*", "no_proxy": "*"}

    def _next(self, label):
        self.counter += 1
        base = self.scratch / "results" / f"{self.counter:04d}-{label}"
        base.mkdir(mode=0o700)
        for name in ("home", "tmp"):
            (base / name).mkdir(mode=0o700)
        return base

    def command(self, request):
        return [_interpreter(), "-s", "-B", "-c", DRIVER, json.dumps(request, sort_keys=True)]

    def _record(self, tier, **extra):
        self.tiers[tier] = self.tiers.get(tier, 0) + 1
        if self.isolation == "os":
            row = {"mode": "os", "tier": tier, "launcher": "governor.sandbox_run", "fs_isolated": tier == "governor-full",
                   "network": "private-loopback" if tier == "governor-full" else "not-run", "environment": "exact-minimal",
                   "opt_in": False}
        else:
            row = {"mode": "process-only", "tier": tier, "launcher": "subprocess", "fs_isolated": False,
                   "network": "python-guard-only", "environment": "exact-minimal", "opt_in": True,
                   "audit_log": governor.AUDIT_FILE}
        row.update(extra)
        return row

    def summary(self):
        """The isolation mode of this sandbox and how many runs used each tier."""
        return {"mode": self.isolation, "tiers": dict(sorted(self.tiers.items())),
                "os_sandbox": self.isolation == "os" and set(self.tiers) <= {"governor-full"} and bool(self.tiers),
                "audit_log": self.audit_log}

    def _readable(self):
        """Interpreter trees outside the system directories (a venv, a tool cache) stay readable."""
        home = os.path.realpath(os.path.expanduser("~"))
        found = set()
        for prefix in (sys.prefix, sys.base_prefix):
            real = os.path.realpath(prefix)
            if any(real == root or real.startswith(root + os.sep) for root in governor.SYSTEM_DIRS):
                continue
            if home == real or home.startswith(real + os.sep):
                continue  # never expose the caller's home directory
            found.add(real)
        return sorted(found)

    def _execute(self, root, request, base, timeout):
        """Run the driver once; returns (status, exit_code, log_text, isolation)."""
        env = self.env(base)
        if self.isolation == "process-only":
            log, token = base / "driver.log", secrets.token_hex(16)
            with log.open("wb") as stream:
                process = subprocess.Popen([_interpreter(), "-I", "-S", "-c", REAPER, *self.command(request)],
                                           cwd=str(root), env={**env, RUN_MARKER: token},
                                           stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                                           start_new_session=True, preexec_fn=_output_limit)
                try:
                    code, status = process.wait(timeout=timeout), "ok"
                except subprocess.TimeoutExpired:
                    code, status = None, "timeout"
                finally:
                    _stop(process)
                    _sweep(token)
            return status, code, _tail(log, 4000).decode("utf-8", "replace"), self._record("process-only")
        probe = governor.isolation_probe()
        if probe["tier"] != "full":
            reason = "the governor's full OS sandbox is not available on this host (tier %s)" % probe["tier"]
            return "refused", None, reason, self._record("refused", reason=reason)
        argv = [shutil.which("env", path="/usr/bin:/bin") or "/usr/bin/env", "-i",
                *(f"{name}={value}" for name, value in sorted(env.items())), *self.command(request)]
        try:
            run = governor.sandbox_run(argv, cwd=str(base), timeout=timeout, network=False, loopback=True,
                                       allowed_paths=[str(base)], read_paths=[str(root), *self._readable()],
                                       memory_mb=SANDBOX_MEMORY_MB, nofile=SANDBOX_NOFILE, file_mb=SANDBOX_FILE_MB)
        except governor.GovernorDenied as error:
            reason = "governor refused the sandbox: %s" % error.reason
            return "refused", None, reason, self._record("refused", reason=reason)
        if run["fs_isolated"] is not True or run["network_isolated"] is not True:
            reason = "the governor did not establish filesystem and network isolation"
            return "refused", None, reason, self._record("refused", reason=reason)
        status = "timeout" if run["limit"] in ("timeout", "cpu") else "ok"
        text = (run["stdout"] + run["stderr"])[-4000:]
        return status, None if status == "timeout" else run["returncode"], text, self._record("governor-full", limit=run["limit"])

    def run(self, root, request, *, timeout=None, label="run"):
        """Run one driver mode; returns its JSON result plus ``status`` (ok/timeout/crashed/refused)
        and ``isolation`` (the mode and tier this run actually used)."""
        return self._run_at(self._next(label), root, request, timeout)

    def _run_at(self, base, root, request, timeout):
        out = base / "result.json"
        request = {**request, "root": str(pathlib.Path(root).resolve()), "out": str(out)}
        status, code, text, isolation = self._execute(root, request, base, timeout or self.timeout)
        if status == "refused":
            return {"status": "refused", "exit_code": None, "log_tail": "", "reason": text, "isolation": isolation}
        if status == "timeout":
            return {"status": "timeout", "exit_code": None, "log_tail": "", "isolation": isolation}
        tail = _redact(text[-2000:])
        if not out.is_file() or out.is_symlink() or out.stat().st_size > MAX_RESULT_BYTES:
            return {"status": "crashed", "exit_code": code, "log_tail": tail, "isolation": isolation}
        try:
            data = json.loads(out.read_text(encoding="utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            return {"status": "crashed", "exit_code": code, "log_tail": tail, "isolation": isolation}
        if not isinstance(data, dict):
            return {"status": "crashed", "exit_code": code, "log_tail": tail, "isolation": isolation}
        data.update(status="ok", exit_code=code, log_tail=tail, isolation=isolation)
        return data

    def run_tests(self, root, start, pattern, *, only=None, coverage=False, timeout=None):
        request = {"mode": "tests", "start": start, "pattern": pattern, "coverage": coverage, "only": None if only is None else sorted(only)}
        return self.run(root, request, timeout=timeout, label="tests")

    def http(self, root, script, args, requests, *, ready_path="/", timeout=10):
        """Start the target app and send ``requests`` ([{method, target, body?}]) to it from inside
        the same sandbox (its loopback is private, so probing cannot happen from the host).
        Returns {status, ready, exit_code, log_tail, responses, isolation}; each response is
        {status, content_type, body: bytes} or {error}."""
        port, base = _free_port(), self._next("app")
        argv = [arg.replace("{port}", str(port)).replace("{db}", str(base / "app.db")) for arg in args]
        log = base / "app.log"
        request = {"mode": "probe", "script": script, "argv": argv, "port": port, "ready_path": ready_path,
                   "startup_timeout": timeout, "requests": list(requests), "driver": DRIVER, "log": str(log)}
        result = self._run_at(base, root, request, min(900, timeout + 6 * len(request["requests"]) + 20))
        if result["status"] != "ok":
            return {"status": result["status"], "ready": False, "exit_code": result.get("exit_code"),
                    "log_tail": result.get("log_tail", ""), "responses": [], "reason": result.get("reason"),
                    "isolation": result["isolation"]}
        tail = "" if result.get("ready") else _redact(_tail(log, 2000).decode("utf-8", "replace")) if log.is_file() and not log.is_symlink() else ""
        responses = []
        for row in result.get("responses", []):
            if isinstance(row, dict) and "error" in row:
                responses.append({"error": str(row["error"])[:80]})
            elif isinstance(row, dict) and isinstance(row.get("status"), int) and isinstance(row.get("body"), str):
                try:
                    body = base64.b64decode(row["body"], validate=True)[:MAX_FILE_BYTES]
                except ValueError:
                    responses.append({"error": "BadResponse"})
                    continue
                responses.append({"status": row["status"], "content_type": str(row.get("content_type") or ""), "body": body})
            else:
                responses.append({"error": "BadResponse"})
        return {"status": "ok", "ready": result.get("ready") is True, "exit_code": result.get("app_exit_code"),
                "log_tail": tail, "responses": responses, "isolation": result["isolation"]}


@contextlib.contextmanager
def _sandbox(sandbox, timeout=60):
    if sandbox is not None:
        yield sandbox
        return
    with tempfile.TemporaryDirectory(prefix="gaie-detect-") as scratch:
        yield Sandbox(scratch, timeout=timeout)


# --------------------------------------------------------------------------- runtime detectors

def load_contracts(root, rel):
    data = _obj(_load_json(root, rel), {"schema_version", "contracts"}, (), "contracts")
    _need(data["schema_version"] == 1 and type(data["schema_version"]) is int, "contracts: unknown schema_version")
    _need(isinstance(data["contracts"], list) and len(data["contracts"]) <= 100, "contracts: bounded list")
    for contract in data["contracts"]:
        _obj(contract, {"id", "consumer", "interactions"}, (), "contract")
        _need(isinstance(contract["id"], str) and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", contract["id"]), "contract.id: slug")
        _need(isinstance(contract["consumer"], str) and 0 < len(contract["consumer"]) <= 80, "contract.consumer")
        _need(isinstance(contract["interactions"], list) and 0 < len(contract["interactions"]) <= 50, "contract.interactions")
        for row in contract["interactions"]:
            _obj(row, {"request", "response"}, (), "interaction")
            request = _obj(row["request"], {"method", "path"}, {"body"}, "interaction.request")
            _need(request["method"] in METHODS and PROBE_PATH.fullmatch(request["path"]) is not None, "interaction.request: method/path")
            response = _obj(row["response"], {"status"}, {"shape", "json"}, "interaction.response")
            _int(response["status"], 100, 599, "interaction.response.status")
            _shape(response.get("shape", {}))
    return data


def _probe(response, expected_status, kind, shape, exact=None):
    """Judge one response returned by ``Sandbox.http`` against the expectation."""
    if "error" in response:
        return {"error": response["error"]}
    status, content_type, data = response["status"], response["content_type"], response["body"]
    problems, value = [], None
    if status != expected_status:
        problems.append(f"status:{status}")
    if kind == "json" or shape or exact is not None:
        try:
            value = json.loads(data.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            problems.append("body-not-json")
        else:
            problems += shape_mismatches(value, shape or {})
            if exact is not None and value != exact:
                problems.append("json-mismatch")
    elif kind == "html" and "html" not in content_type:
        problems.append("content-type")
    return {"status": status, "problems": problems}


def detect_http(root, files=None, manifest=None, *, sandbox=None, only_routes=None):
    """Start the app and probe declared routes (broken APIs) and consumer contracts (integrations)."""
    root, manifest = pathlib.Path(root).resolve(), manifest or {}
    files = list_files(root) if files is None else files
    app = manifest.get("app")
    if app is None:
        reason = "no app declared in healing.json"
        return (_report("broken-apis", "not-configured", reason=reason, method="loopback-http"),
                _report("integrations", "not-configured", reason=reason, method="contract-runner"))
    spec = load_route_spec(root, manifest["route_spec"]) if manifest.get("route_spec") else None
    probes = []
    if spec is not None:
        for row in spec["routes"]:
            if row["method"] == "GET" and (only_routes is None or row["path"] in only_routes):
                response = row["response"]
                probes.append((row["path"], row.get("probe", row["path"]), response.get("status", 200), response.get("type", "json"), response.get("shape", {})))
    else:
        source = read_text(root, app.get("routes_module", app["script"])) or ""
        for row in route_table(source, app.get("routes_variable", "ROUTES"))[1]:
            if row["method"] == "GET" and ROUTE_PATH.fullmatch(row["path"]) and (only_routes is None or row["path"] in only_routes):
                probes.append((row["path"], row["path"], None, "any", {}))
    contracts = load_contracts(root, manifest["contracts"]) if manifest.get("contracts") and only_routes is None else None
    api, integration = [], []
    interactions = [(contract, index, row) for contract in (contracts or {"contracts": []})["contracts"]
                    for index, row in enumerate(contract["interactions"])]
    requests = [{"method": "GET", "target": target} for _, target, _, _, _ in probes]
    requests += [{"method": row["request"]["method"], "target": row["request"]["path"], "body": row["request"].get("body")}
                 for _, _, row in interactions]
    with _sandbox(sandbox) as box:
        server = box.http(root, app["script"], app.get("args", []), requests, ready_path=app.get("ready_path", "/"),
                          timeout=app.get("startup_timeout_s", 10))
    if server["status"] == "refused":
        reason = f"runtime run refused: {server['reason']}"
        return (_report("broken-apis", "refused", reason=reason, method="loopback-http", extra={"isolation": server["isolation"]}),
                _report("integrations", "refused", reason=reason, method="contract-runner", extra={"isolation": server["isolation"]}))
    if not server["ready"]:
        evidence = {"exit_code": server["exit_code"], "log_tail": server["log_tail"]}
        failed = finding("broken-apis", "app-start-failed", app["script"], None, app["script"], evidence, "critical")
        return (_report("broken-apis", "ran", [failed], method="loopback-http", extra={"isolation": server["isolation"]}),
                _report("integrations", "skipped", reason="app did not start", method="contract-runner"))
    responses = server["responses"] + [{"error": "NoResponse"}] * (len(requests) - len(server["responses"]))
    for (path, target, status, kind, shape), response in zip(probes, responses):
        result = _probe(response, status if status is not None else 200, kind, shape)
        if "error" in result:
            api.append(finding("broken-apis", "api-unreachable", app["script"], None, f"GET {path}", {"route": path, "error": result["error"]}, "high"))
        elif status is None and result["status"] < 500:
            continue
        elif result["status"] >= 500:
            api.append(finding("broken-apis", "api-error-status", app["script"], None, f"GET {path}", {"route": path, "status": result["status"], "expected_status": status}, "high"))
        elif result["problems"]:
            kind_name = "api-status-mismatch" if any(p.startswith("status:") for p in result["problems"]) else "api-shape-mismatch"
            api.append(finding("broken-apis", kind_name, app["script"], None, f"GET {path}", {"route": path, "status": result["status"], "problems": result["problems"]}, "medium"))
    for (contract, index, row), response in zip(interactions, responses[len(probes):]):
        request, expected = row["request"], row["response"]
        result = _probe(response, expected["status"], "json" if "shape" in expected or "json" in expected else "any",
                        expected.get("shape", {}), exact=expected.get("json"))
        problems = [result["error"]] if "error" in result else result["problems"]
        if problems:
            integration.append(finding("integrations", "contract-failed", manifest["contracts"], None, f"{contract['id']}#{index}",
                                       {"contract": contract["id"], "consumer": contract["consumer"], "interaction": index,
                                        "route": request["path"].split("?")[0], "expected_status": expected["status"],
                                        "status": result.get("status"), "problems": problems}, "high"))
    integration_report = (_report("integrations", "not-configured", reason="no contracts declared", method="contract-runner") if contracts is None
                          else _report("integrations", "ran", integration, method="contract-runner (loopback http)",
                                       extra={"interactions": sum(len(c["interactions"]) for c in contracts["contracts"]),
                                              "isolation": server["isolation"]}))
    return (_report("broken-apis", "ran", api, method="loopback-http", extra={"probes": len(probes), "isolation": server["isolation"]}),
            integration_report)


def detect_memory(root, manifest=None, *, sandbox=None):
    """tracemalloc growth across repeated calls of declared functions (child process)."""
    root, manifest = pathlib.Path(root).resolve(), manifest or {}
    checks = manifest.get("memory")
    if not checks:
        return _report("memory", "not-configured", reason="no memory checks declared", method="tracemalloc")
    out, measured, isolation = [], [], None
    with _sandbox(sandbox) as box:
        for row in checks:
            result = box.run(root, {"mode": "memory", "module": row["module"], "function": row["function"], "args": row.get("args", []), "calls": row["calls"]}, label="memory")
            symbol = f"{row['module']}:{row['function']}"
            isolation = result["isolation"]
            if result["status"] == "refused":
                return _report("memory", "refused", reason=f"runtime run refused: {result['reason']}", method="tracemalloc",
                               extra={"isolation": isolation})
            if result["status"] != "ok":
                out.append(finding("memory", "memory-check-failed", row["module"].replace(".", "/") + ".py", None, symbol, {"status": result["status"], "log_tail": result.get("log_tail", "")}, "medium"))
                continue
            samples = result["samples_bytes"]
            deltas = [b - a for a, b in zip(samples, samples[1:])]
            growth = samples[-1] - samples[0]
            measured.append({"function": symbol, "growth_bytes": growth, "calls_per_round": row["calls"]})
            if growth >= row["threshold_bytes"] and all(delta > 0 for delta in deltas):
                top = result["top"][0] if result["top"] else [row["module"].replace(".", "/") + ".py", None, growth, 0]
                out.append(finding("memory", "memory-growth", top[0], top[1], symbol,
                                   {"growth_bytes": growth, "round_deltas": deltas, "calls_per_round": row["calls"], "threshold_bytes": row["threshold_bytes"], "top_sites": result["top"]}, "high"))
    return _report("memory", "ran", out, method="tracemalloc (measured in a child process)", extra={"measured": measured, "isolation": isolation})


def detect_performance(root, manifest=None, *, sandbox=None):
    """Median wall-clock time per call vs a stored baseline with tolerance (measured, noisy)."""
    root, manifest = pathlib.Path(root).resolve(), manifest or {}
    config = manifest.get("performance")
    if not config:
        return _report("performance", "not-configured", reason="no performance baseline declared", method="perf_counter")
    data = _obj(_load_json(root, config["baseline"]), {"schema_version", "functions"}, {"note"}, "performance baseline")
    _need(isinstance(data["functions"], dict) and len(data["functions"]) <= 50, "performance baseline: functions")
    out, measured, isolation = [], [], None
    with _sandbox(sandbox) as box:
        for symbol, row in sorted(data["functions"].items()):
            _need(isinstance(symbol, str) and re.fullmatch(r"[A-Za-z_][\w.]*:[A-Za-z_][\w.]*", symbol), "performance: module:function key")
            _obj(row, {"median_ms", "tolerance"}, {"args", "repeats", "number"}, "performance entry")
            baseline = _number(row["median_ms"], 1e-6, 1e6, "median_ms")
            tolerance = _number(row["tolerance"], 1, 1000, "tolerance")
            module, function = symbol.split(":")
            _callable_spec({"module": module, "function": function, "args": row.get("args", [])}, (), "performance")
            result = box.run(root, {"mode": "timing", "module": module, "function": function, "args": row.get("args", []),
                                    "repeats": _int(row.get("repeats", 5), 3, 50, "repeats"), "number": _int(row.get("number", 100), 1, 100000, "number")}, label="timing")
            path = module.replace(".", "/") + ".py"
            isolation = result["isolation"]
            if result["status"] == "refused":
                return _report("performance", "refused", reason=f"runtime run refused: {result['reason']}", method="perf_counter",
                               extra={"isolation": isolation})
            if result["status"] != "ok":
                out.append(finding("performance", "performance-check-failed", path, None, symbol, {"status": result["status"], "log_tail": result.get("log_tail", "")}, "medium"))
                continue
            ratio = result["median_ms"] / baseline
            measured.append({"function": symbol, "median_ms": result["median_ms"], "baseline_ms": baseline, "ratio": ratio})
            if ratio > tolerance:
                out.append(finding("performance", "performance-regression", path, None, symbol,
                                   {"median_ms": result["median_ms"], "baseline_ms": baseline, "ratio": ratio, "tolerance": tolerance, "samples_ms": result["samples_ms"]}, "medium"))
    return _report("performance", "ran", out, method="perf_counter median (measured wall clock, not deterministic)",
                   extra={"measured": measured, "isolation": isolation})


# --------------------------------------------------------------------------- orchestration

def run_all(root, manifest=None, *, tests_dir=None, runtime=False, sandbox=None, ffprobe="auto", only=None, security_baseline=None):
    """Run every detector; runtime ones only when ``runtime=True`` (execute target code)."""
    root = pathlib.Path(root).resolve()
    manifest = load_manifest(root) if manifest is None else validate_manifest(manifest, root) if manifest else {}
    files = list_files(root)
    wanted = set(DETECTORS if only is None else only)
    _need(wanted <= set(DETECTORS), "Unknown detector")
    baseline = security_baseline
    if baseline is None and manifest.get("security_baseline"):
        baseline = _load_json(root, manifest["security_baseline"])
        _need(isinstance(baseline, list) and all(isinstance(item, str) for item in baseline), "security baseline: list of fingerprints")
    spec_queries = []
    if manifest.get("route_spec"):
        for row in load_route_spec(root, manifest["route_spec"])["routes"]:
            query = row.get("implementation", {}).get("query")
            if isinstance(query, str):
                spec_queries.append((manifest["route_spec"], None, query))
    reports = {}
    static = {
        "broken-routes": lambda: detect_broken_routes(root, files, manifest),
        "dead-code": lambda: detect_dead_code(root, files, tests_dir=tests_dir, entrypoints=manifest.get("entrypoints", ())),
        "duplicates": lambda: detect_duplicates(root, files, tests_dir=tests_dir),
        "dependencies": lambda: detect_dependencies(root, files, manifest),
        "security": lambda: detect_security(root, files, baseline=baseline),
        "database": lambda: detect_database(root, files, manifest, tests_dir=tests_dir, extra_queries=spec_queries),
        "media": lambda: detect_media(root, files, ffprobe=ffprobe),
    }
    for name, run in static.items():
        if name in wanted:
            reports[name] = _guarded(name, run)
    skipped = "runtime detectors execute target code; pass runtime=True on a disposable copy"
    with _sandbox(sandbox) as box:
        if wanted & {"broken-apis", "integrations"}:
            if runtime:
                pair = _guarded("broken-apis", lambda: detect_http(root, files, manifest, sandbox=box))
                if isinstance(pair, tuple):
                    reports["broken-apis"], reports["integrations"] = pair
                else:
                    reports["broken-apis"], reports["integrations"] = pair, _report("integrations", "error", reason=pair["reason"])
            else:
                for name in ("broken-apis", "integrations"):
                    reports[name] = _report(name, "skipped", reason=skipped)
        for name, run in (("memory", lambda: detect_memory(root, manifest, sandbox=box)), ("performance", lambda: detect_performance(root, manifest, sandbox=box))):
            if name in wanted:
                reports[name] = _guarded(name, run) if runtime else _report(name, "skipped", reason=skipped)
    ordered = [reports[name] for name in DETECTORS if name in reports]
    findings = sorted((row for report in ordered for row in report["findings"]), key=lambda row: (DETECTORS.index(row["detector"]), row["id"]))
    return {"detectors": ordered, "findings": findings, "runtime_executed": bool(runtime),
            "counts": {severity: sum(1 for row in findings if row["severity"] == severity) for severity in SEVERITIES}}


def _guarded(name, run):
    try:
        return run()
    except DetectorError:
        raise
    except Exception as error:  # a detector bug is reported, never read as a pass
        return _report(name, "error", reason=type(error).__name__)
