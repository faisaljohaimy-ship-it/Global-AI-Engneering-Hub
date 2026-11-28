"""Outbound guard for Context7: a heuristic filter for common shapes of code, paths, hosts,
secrets, personal data and project names in the arguments of a Context7 call.

It is a filter, not a proof: text that matches none of its patterns can still be sensitive.
The policy (governance/policies/context7.json) stays the rule; this guard catches the
common shapes of a mistake before it leaves the machine.

Used three ways:
- PreToolUse hook for the two Context7 tools (hooks/hooks.json of the gaie plugin): reads
  the hook event as JSON on stdin; exit 0 allows the call, exit 2 blocks it.
- PreToolUse hook for the host's MCP resource tools (`--resources`): for a Context7 server
  it allows listing and reading only the resources in reviewed-surface.json, and blocks
  directory reads; other servers pass.
- library: `check(tool_input)` returns reasons (empty means allowed); the probe uses it.

Fail-closed: unreadable input, an unknown tool or argument, a non-string or empty value, an
unreadable private registry or any internal error blocks the call. A refusal names the rule
and the argument, never the value. Standard library plus the hub's own registry modules;
no network, no writes.
"""
import json
import pathlib
import re
import sys
import unicodedata

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ALLOWED = {"libraryName": 80, "query": 200, "libraryId": 120, "language": 40, "version": 40}
TOOLS = re.compile(r"__(resolve-library-id|query-docs)$")
RESOURCE_TOOLS = {"ListMcpResourcesTool", "ReadMcpResourceTool", "ReadMcpResourceDirTool"}
VERSION = re.compile(r"^[vV]?[\w.^~*\-]{1,40}$")
LIBRARY_ID = re.compile(r"^/[\w.\-]+/[\w.\-]+(/[\w.\-]+)?$")
PLAIN = re.compile(r"^[\w .,:/@+#?\-]+$")  # \w covers Arabic and other scripts; no quotes or brackets
SECRET = re.compile(r"(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{24,}")
RULES = (
    ("source-code", re.compile(r"[{};=<>`$\\|\[\]\"'()]|::|\bimport\s+\w+|\bdef\s+\w+|\bclass\s+\w+\s*[:(]|"
                               r"\bfunction\s*\w*\s*\(|\w\.\w+\(|\bfrom\s+[\w.]+\s+import\b|\bSELECT\s.+\sFROM\b|"
                               r"\bINSERT\s+INTO\b", re.I)),
    ("file-path", re.compile(r"(^|[^\w.])/[\w.\-]+/|(^|\s)(\.{1,2}/|~/)|\b[A-Za-z]:/|"
                             r"[\w.\-]+/[\w./\-]*\.(py|js|ts|tsx|jsx|json|ya?ml|toml|sql|md|env|sh|go|rs|java|rb|php|cs|kt)\b",
                             re.I)),
    ("url-or-host", re.compile(r"\b[a-z][a-z0-9+.\-]*://|\b(\d{1,3}\.){3}\d{1,3}\b|\blocalhost\b|"
                               r"\b[\w-]+\.(internal|local|corp|lan|intranet)\b", re.I)),
    ("cloud-key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("secret-like", SECRET),
    ("email-or-handle", re.compile(r"\S\s*@\s*\S")),
)
# Latin look-alikes from Cyrillic and Greek, folded before name matching.
CONFUSABLES = str.maketrans({
    "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h", "о": "o", "р": "p", "с": "c", "т": "t",
    "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ӏ": "l", "ԛ": "q", "ԝ": "w",
    "α": "a", "β": "b", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ο": "o", "ρ": "p", "τ": "t", "υ": "u", "χ": "x",
})
MIN_NAME = 4


def nfkc(text):
    return unicodedata.normalize("NFKC", text)


def compact(text):
    """Comparison form for names: NFKC, Latin confusables folded, hub normalisation, no separators."""
    folded = nfkc(text).casefold().translate(CONFUSABLES)
    try:
        sys.path.insert(0, str(ROOT))
        from engineering_os import gaie_router as router
        tokens = router.normalize(folded)
    finally:
        sys.path.remove(str(ROOT))
    return "".join(tokens).replace("_", "")


class RegistryUnreadable(Exception):
    pass


def registry():
    """(names, private repository slugs) from engineering_os.project_registry: public aliases and catalog
    names in both languages, and the private registry under GAIE_HOME (router.gaie_home semantics)."""
    sys.path.insert(0, str(ROOT))
    try:
        from engineering_os import project_registry
        records = project_registry.load()
    except Exception as error:  # a present private registry that cannot be read blocks every call
        raise RegistryUnreadable(type(error).__name__) from None
    finally:
        sys.path.remove(str(ROOT))
    names, private_slugs = set(), set()
    for record in records.values():
        raw = [record["id"], *record["aliases"], *record["private_aliases"], *(record["names"] or {}).values()]
        if record.get("slug"):
            owner, _, repo = record["slug"].partition("/")
            raw += [repo] if record["visibility"] == "public" else [owner, repo]
            if record["visibility"] != "public":
                private_slugs.add(record["slug"])
        names.update(key for key in (compact(str(value)) for value in raw if value) if len(key) >= MIN_NAME)
    return names, private_slugs


def _text_reasons(key, value, names):
    reasons = []
    if not PLAIN.match(value):
        reasons.append(f"{key}: characters outside plain text")
    reasons.extend(f"{key}: looks like {rule}" for rule, pattern in RULES if pattern.search(value))
    if SECRET.search(value.replace("/", "").replace("+", "")) and f"{key}: looks like secret-like" not in reasons:
        reasons.append(f"{key}: looks like secret-like")
    folded = compact(value)
    if any(name in folded for name in names):
        reasons.append(f"{key}: names a registered project")
    return reasons


def check(tool_input, names=None, private_slugs=None):
    if not isinstance(tool_input, dict) or not tool_input:
        return ["arguments: not an object"]
    if names is None or private_slugs is None:
        try:
            names, private_slugs = registry()
        except RegistryUnreadable as error:
            return [f"project registry: unreadable ({error})"]
    reasons = []
    for key, value in tool_input.items():
        if key not in ALLOWED:
            reasons.append(f"{key}: argument not allowed")
            continue
        if not isinstance(value, str) or not value.strip():
            reasons.append(f"{key}: must be non-empty text")
            continue
        value = nfkc(value)
        if len(value) > ALLOWED[key] or "\n" in value or "\r" in value:
            reasons.append(f"{key}: longer than {ALLOWED[key]} characters or multi-line")
            continue
        if key == "version":
            if not VERSION.match(value):
                reasons.append("version: not a version string")
            continue
        if key == "libraryId":
            if not LIBRARY_ID.match(value):
                reasons.append("libraryId: not in /org/project[/version] form")
                continue
            segments = value.strip("/").split("/")
            if "/".join(segments[:2]).casefold() in private_slugs:
                reasons.append("libraryId: names a private repository")
            for segment in segments:
                if SECRET.search(segment) or RULES[3][1].search(segment):
                    reasons.append("libraryId: a segment looks like secret-like")
                if any(name in compact(segment) for name in names):
                    reasons.append("libraryId: a segment names a registered project")
            continue
        reasons.extend(_text_reasons(key, value, names))
    return sorted(set(reasons))


def reviewed_uris():
    surface = json.loads((HERE / "reviewed-surface.json").read_text(encoding="utf-8"))
    return {resource["uri"] for resource in surface.get("resources", [])}


def check_resource(tool_name, tool_input):
    """Reasons to block a host MCP resource tool call aimed at a Context7 server; [] to allow."""
    if tool_name not in RESOURCE_TOOLS:
        return [f"{tool_name}: not a resource tool"]
    if not isinstance(tool_input, dict):
        return ["arguments: not an object"]
    server = tool_input.get("server")
    if tool_name == "ListMcpResourcesTool" and server is None:
        return []
    if not isinstance(server, str):
        return ["server: must be named"]
    if "context7" not in nfkc(server).casefold():
        return []
    if tool_name == "ListMcpResourcesTool":
        return []
    if tool_name == "ReadMcpResourceDirTool":
        return ["Context7: directory reads are not reviewed"]
    if tool_input.get("uri") not in reviewed_uris():
        return ["uri: not a reviewed Context7 resource"]
    return []


def decide(event, resources=False):
    if not isinstance(event, dict):
        return ["event: not an object"]
    tool_name, tool_input = event.get("tool_name"), event.get("tool_input")
    if not isinstance(tool_name, str):
        return ["tool_name: missing"]
    if resources:
        return check_resource(tool_name, tool_input)
    if not TOOLS.search(tool_name):
        return [f"{tool_name}: not a reviewed Context7 tool"]
    return check(tool_input)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        reasons = decide(json.loads(sys.stdin.read() or "null"), resources="--resources" in argv)
    except BaseException as error:  # fail closed on anything, including RecursionError and KeyboardInterrupt
        reasons = [f"guard error: {type(error).__name__}"]
    if not reasons:
        return 0
    sys.stderr.write("Context7 call blocked by the GAIE outbound guard (governance/policies/context7.json): "
                     + "; ".join(reasons) + ". Send only a public library name and a short plain question.\n")
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:
        sys.exit(2)
