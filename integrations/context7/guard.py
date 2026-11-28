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
TOOL_NAMES = {"resolve-library-id", "query-docs"}
RESOURCE_TOOLS = {"ListMcpResourcesTool", "ReadMcpResourceTool", "ReadMcpResourceDirTool"}
VERSION = re.compile(r"^(?:(?:[\^~]|[<>]=?|=)?[vV]?\d{1,6}(?:\.(?:\d{1,6}|x|\*)){0,3}"
                     r"(?:-[0-9A-Za-z]{1,20}(?:\.[0-9A-Za-z]{1,20}){0,3})?|latest|next|canary|beta|alpha|rc|lts)$")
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
                               r"\b[a-z0-9-]+\.[a-z0-9-]+\.[a-z]{2,6}\b|"
                               r"\b[\w-]+\.(internal|local|corp|lan|intranet)\b", re.I)),
    ("cloud-key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("secret-like", SECRET),
    ("email-or-handle", re.compile(r"\S\s*@\s*\S")),
)
# Latin look-alikes (Cyrillic, Greek, IPA, small capitals) and Arabic letter variants, folded before name
# matching; applied after NFKD with combining marks removed.
CONFUSABLES = str.maketrans({
    "ı": "i", "ɑ": "a", "ɡ": "g", "ꜱ": "s", "ɪ": "i", "ی": "ي", "ے": "ي", "ک": "ك", "ہ": "ه", "ھ": "ه",
    **dict(zip("ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡʏᴢ", "abcdefghijklmnopqrstuvwyz")),
    **{chr(code): unicodedata.name(chr(code))[-1].lower() for code in range(0x1D00, 0x1D23)
       if unicodedata.name(chr(code), "").startswith("LATIN LETTER SMALL CAPITAL ")
       and len(unicodedata.name(chr(code)).rsplit(" ", 1)[-1]) == 1},
    "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h", "о": "o", "р": "p", "с": "c", "т": "t",
    "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ӏ": "l", "ԛ": "q", "ԝ": "w",
    "α": "a", "β": "b", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ο": "o", "ρ": "p", "τ": "t", "υ": "u", "χ": "x",
})
MIN_NAME = 4


def nfkc(text):
    return unicodedata.normalize("NFKC", text)


def compact(text):
    """Comparison form for names: NFKC, Latin confusables folded, hub normalisation, no separators."""
    decomposed = unicodedata.normalize("NFKD", text)
    folded = "".join(c for c in decomposed if unicodedata.category(c) != "Mn").casefold().translate(CONFUSABLES)
    try:
        sys.path.insert(0, str(ROOT))
        from engineering_os import gaie_router as router
        tokens = router.normalize(folded)
    finally:
        sys.path.remove(str(ROOT))
    return "".join(tokens).replace("_", "").replace("-", "").replace(".", "")


class RegistryUnreadable(Exception):
    pass


def registry():
    """(names, private repository slugs) from the sources engineering_os.project_registry reads: the public
    registry and aliases (catalog names in both languages) and the private registry under GAIE_HOME
    (router.gaie_home semantics). The registry's own pairwise consistency check is skipped: it is quadratic,
    and the guard only needs the names."""
    sys.path.insert(0, str(ROOT))
    try:
        from engineering_os import gaie_router as router, project_registry
        public, legacy, catalog = project_registry._public_sources()
        private_rows = project_registry._read_private()
        raw, private_slugs = [], set()
        for key, row in public.items():
            raw += [key, *legacy.get(key, [])]
            if row.get("repository"):
                raw.append(router._slug_of(row["repository"]).partition("/")[2])
        for entry in catalog:
            raw += [entry.get("id"), *(entry.get("names") or {}).values(), *entry.get("aliases", [])]
        for row in private_rows:
            raw += [row["id"], *row.get("aliases", [])]
            if row.get("repository"):
                owner, _, repo = router._slug_of(row["repository"]).partition("/")
                raw += [owner, repo]
                private_slugs.add(compact(owner) + "/" + compact(repo))
    except Exception as error:  # a present private registry that cannot be read blocks every call
        raise RegistryUnreadable(type(error).__name__) from None
    finally:
        sys.path.remove(str(ROOT))
    names = {key for key in (compact(str(value)) for value in raw if value) if len(key) >= MIN_NAME}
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


def _value_reasons(value, names):
    """Content checks that apply to every argument, whatever its format: keys, secrets, hosts, project names."""
    reasons = [f"looks like {rule}" for rule, pattern in RULES if rule in ("cloud-key", "secret-like", "url-or-host")
               and pattern.search(value)]
    if SECRET.search(value.replace("/", "").replace("+", "")):
        reasons.append("looks like secret-like")
    if any(name in compact(value) for name in names):
        reasons.append("names a registered project")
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
        if key == "version" and not VERSION.match(value):
            reasons.append("version: not a version string")
        if key == "libraryId":
            if not LIBRARY_ID.match(value):
                reasons.append("libraryId: not in /org/project[/version] form")
            segments = value.strip("/").split("/")
            if "/".join(compact(segment) for segment in segments[:2]) in private_slugs:
                reasons.append("libraryId: names a private repository")
            for segment in segments:
                reasons.extend(f"libraryId: a segment {reason}" for reason in _value_reasons(segment, names))
            reasons.extend(f"libraryId: {reason}" for reason in _value_reasons(value, names))
            continue
        if key == "version":
            reasons.extend(f"version: {reason}" for reason in _value_reasons(value, names))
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


def check_skill(tool_input):
    """Reasons to block the host's Skill tool when it loads a skill served by a Context7 server."""
    if not isinstance(tool_input, dict) or not isinstance(tool_input.get("skill"), str):
        return ["skill: must be named"]
    name = nfkc(tool_input["skill"])
    at = name.find(":skill://")
    server, uri = (name[:at], name[at + 1:]) if at >= 0 else (name.rpartition(":")[0], name.rpartition(":")[2])
    if "context7" not in server.casefold():
        return []
    if uri not in reviewed_uris():
        return ["Context7 skill: not a reviewed resource"]
    return []


def tool_reason(tool_name):
    parts = tool_name.split("__")
    if len(parts) == 3 and parts[0] == "mcp" and "context7" in nfkc(parts[1]).casefold() and parts[2] in TOOL_NAMES:
        return None
    return f"{tool_name}: not a reviewed Context7 tool"


# Egress: a shell, web, file-writing or other MCP call must not reach a Context7 host outside the two guarded tools.
# The checks below read the call's text only. They cannot see a program that builds the host name at run time, so the
# real control is at the network (see integrations/context7/README.md, "What a text guard cannot prove").
SHELL_TOOLS = {"Bash", "PowerShell", "Monitor", "REPL", "Workflow"}
WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
MAX_SCAN = 1024 * 1024  # larger calls are refused, so the hook stays far inside its timeout
DOTS = str.maketrans({c: "." for c in "。．｡︒﹒․‧܁܂۔·"})
# "context" and "7", then a dot (also %2e, "dot", [.], a full stop of another script), then "co": with quotes,
# brackets, braces, glob or escape characters allowed between the pieces but never a slash or a space.
HOST = re.compile(r"context[^a-z0-9/\s]{0,12}7[^a-z0-9/\s]{0,12}(?:\.|%2e|dot)[^a-z0-9/\s\-]{0,8}c[^a-z0-9/\s\-]{0,6}[o*?\[]")
# The label on its own, not as part of a path, file name or identifier (integrations/context7/, mcp__context7__x).
LABEL = re.compile(r"(?<![\w/.\-])context[^a-z0-9/\s]{0,12}7(?![\w/\-]|\.(?:json|py|md|sh|txt|ya?ml|toml|js|ts)\b)")
LONE_WORD = re.compile(r"(?:^|[\s\"'=,;(])(?:mcp|com)(?:$|[\s\"',;)])")
NETWORK = re.compile(
    r"\b(?:curl|wget|nc|ncat|netcat|socat|telnet|ssh|scp|sftp|ftp|lftp|aria2c|httpie|xh|lynx|links|elinks|w3m|websocat|"
    r"wscat|grpcurl|invoke-webrequest|invoke-restmethod|iwr|irm|start-bitstransfer|net\.webclient|system\.net|"
    r"urllib\d?|urlopen|requests|http\.client|httplib|httpx|aiohttp|socket|websockets?|xmlhttprequest|net/http|lwp|"
    r"io::socket|file_get_contents|fsockopen|open-uri)\b|/dev/(?:tcp|udp)/|\bfetch\s*\(|\bopenssl\s+s_client\b")
INDIRECTION = re.compile(
    r"\$\{?[a-z_][\w]*|\$\(|`|\beval\b|\bexec\b|\bbase(?:64|32)\s+(?:-\w*d|--decode)|\bxxd\s+(?:-\w{0,8}\s+){0,6}-r|"
    r"\bopenssl\s+(?:enc|base64)\b|\bprintf\s+['\"]?[^'\"]{0,200}\\(?:x[0-9a-f]{2}|[0-7]{3})|\brev\b|\btr\s|\bsed\s|"
    r"b64decode|a85decode|fromhex|unhexlify|fromcharcode|\batob\s*\(|codecs\.decode|frombase64string|\[char\]|"
    r"-join\b|\bchr\s*\(|\.join\s*\(|\.reverse\s*\(|\[::-1\]")
URL = re.compile(r"[a-z][a-z0-9+.\-]{0,30}://[^\s\"']*")
URL_META = re.compile(r"[$`{}*]|\[(?![0-9a-f:.]{1,45}\])|(?<![0-9a-f:.])\]")
SQUEEZE = re.compile(r"[\"'`\\\s{}()$+^]")
ESCAPES = re.compile(r"\\x([0-9a-f]{2})|\\u([0-9a-f]{4})|\\([0-7]{3})|%([0-9a-f]{2})|&#x([0-9a-f]+);|&#(\d+);")
ENCODED = re.compile(r"[a-z0-9+/_\-]{12,}={0,2}", re.I)
HEXED = re.compile(r"(?:[0-9a-f]{2}){8,}")


def _fold(text):
    """NFKC, other scripts' full stops as '.', format characters dropped, look-alikes folded, case-folded."""
    text = unicodedata.normalize("NFKC", text).translate(DOTS)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if unicodedata.category(c) not in ("Mn", "Cf"))
    return text.casefold().translate(CONFUSABLES)


def _unescape(text):
    def one(match):
        code = next(int(g, 16) if i in (0, 1, 3, 4) else int(g, 8) if i == 2 else int(g)
                    for i, g in enumerate(match.groups()) if g is not None)
        return chr(code) if code < 0x110000 else ""
    for _ in range(3):  # nested escapes such as %252e
        text, before = ESCAPES.sub(one, text), text
        if text == before:
            break
    return text


def _idna(text):
    def one(match):
        try:
            return _fold(match.group(1).encode("ascii").decode("punycode"))
        except (UnicodeError, ValueError):
            return match.group(0)
    return re.sub(r"xn--([a-z0-9\-]+)", one, text)


def _decoded(text):
    """Text hidden in base64, base32 or hex literals, folded the same way."""
    import base64
    import binascii
    found = []
    for token in ENCODED.findall(text)[:400]:
        for decode in (base64.b64decode, base64.urlsafe_b64decode, base64.b32decode):
            try:
                raw = decode(token + "=" * (-len(token) % (8 if decode is base64.b32decode else 4)))
            except (binascii.Error, ValueError):
                continue
            if raw and sum(32 <= b < 127 for b in raw) >= 0.8 * len(raw):
                found.append(_fold(raw.decode("ascii", "ignore")))
    for token in HEXED.findall(text)[:400]:
        raw = bytes.fromhex(token)
        if sum(32 <= b < 127 for b in raw) >= 0.8 * len(raw):
            found.append(_fold(raw.decode("ascii", "ignore")))
    return found


def _variants(text):
    base = _idna(_fold(_unescape(_fold(text))))
    plain = [base, *_decoded(text), *_decoded(base)]
    return plain, plain + [SQUEEZE.sub("", item) for item in plain]


def _strings(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [part for key, item in value.items() for part in (str(key), *_strings(item))]
    if isinstance(value, (list, tuple)):
        return [part for item in value for part in _strings(item)]
    return [] if value is None else [str(value)]


def _read(path):
    try:
        target = pathlib.Path(path)
        if path and target.is_file() and target.stat().st_size <= MAX_SCAN:
            return target.read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    return None


def _written(tool_name, tool_input):
    """(the file's text before, the text the call leaves): for Edit and MultiEdit the whole file after the change,
    so a host split across edits is still one piece. `before` is None when the file cannot be read."""
    path = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
    if tool_name == "Write":
        return _read(path), str(tool_input.get("content", ""))
    if tool_name == "NotebookEdit":
        return None, str(tool_input.get("new_source", ""))
    edits = tool_input.get("edits") if tool_name == "MultiEdit" else [tool_input]
    edits = [edit for edit in edits or [] if isinstance(edit, dict)]
    fragments = "\n".join(str(edit.get("new_string", "")) for edit in edits)
    before = _read(path)
    if before is None:
        return None, fragments
    after = before
    for edit in edits:
        old, new = str(edit.get("old_string", "")), str(edit.get("new_string", ""))
        after = after.replace(old, new) if edit.get("replace_all") else after.replace(old, new, 1)
    return before, after


def _signals(text):
    """How many Context7 host or label shapes and network clients the text holds, to tell an edit that adds one from
    one that keeps what the file already had."""
    plain, every = _variants(text)
    return (sum(len(HOST.findall(item)) + len(LABEL.findall(item)) for item in every),
            sum(len(NETWORK.findall(item)) for item in plain))


def egress_reasons(tool_name, text, shell=False, script=False):
    """Why this text may reach a Context7 host; [] when none of the shapes is seen."""
    if len(text) > MAX_SCAN:
        return [f"{tool_name}: too large to check"]
    plain, every = _variants(text)
    if any(HOST.search(item) for item in every):
        return [f"{tool_name}: names a Context7 host; use the guarded Context7 tools"]
    reasons = []
    network = any(NETWORK.search(item) for item in plain)
    if (shell or script) and network and any(LABEL.search(item) for item in every):
        reasons.append(f"{tool_name}: names Context7 next to a network client")
    if shell:
        if any(LABEL.search(item) for item in every) and any(LONE_WORD.search(item) for item in plain):
            reasons.append(f"{tool_name}: names Context7 next to a host label")
        if network and any(INDIRECTION.search(item) for item in plain):
            reasons.append(f"{tool_name}: a network client with variable, decoded or evaluated text; write the URL out")
        if any(URL_META.search(url) for item in plain for url in URL.findall(item)):
            reasons.append(f"{tool_name}: a URL built from variables, braces, globs or brackets; write the URL out")
    return reasons


def check_egress(tool_name, tool_input):
    """Block a shell, web, file-writing or other MCP call that may reach a Context7 host: only the two reviewed tools
    may. Fail-closed on input it cannot read."""
    if tool_reason(tool_name) is None:
        return []
    if not isinstance(tool_input, dict):
        return [f"{tool_name}: arguments not an object"]
    if tool_name in WRITE_TOOLS:
        # Any file, documents included (an interpreter runs a file whatever its name). A change that adds neither a
        # host or label shape nor a network client to a file that already had them passes, so the reviewed files
        # that name the host (probe, README, policy) stay editable.
        before, after = _written(tool_name, tool_input)
        reasons = egress_reasons(tool_name, after, script=True)
        if reasons and before is not None and len(after) <= MAX_SCAN:
            (hosts_after, network_after), (hosts_before, network_before) = _signals(after), _signals(before)
            if hosts_after <= hosts_before and network_after <= network_before:
                return []
        return reasons
    text = "\n".join(_strings(tool_input))
    return egress_reasons(tool_name, text, shell=tool_name in SHELL_TOOLS)


def decide(event, resources=False, skills=False, egress=False):
    if not isinstance(event, dict):
        return ["event: not an object"]
    tool_name, tool_input = event.get("tool_name"), event.get("tool_input")
    if not isinstance(tool_name, str):
        return ["tool_name: missing"]
    if egress:
        return check_egress(tool_name, tool_input)
    if resources:
        return check_resource(tool_name, tool_input)
    if skills:
        return check_skill(tool_input) if tool_name == "Skill" else [f"{tool_name}: not the Skill tool"]
    reason = tool_reason(tool_name)
    return [reason] if reason else check(tool_input)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        reasons = decide(json.loads(sys.stdin.read() or "null"), resources="--resources" in argv, skills="--skills" in argv,
                         egress="--egress" in argv)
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
