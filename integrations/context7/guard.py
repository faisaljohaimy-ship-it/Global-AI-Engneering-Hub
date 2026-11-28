"""Outbound guard for Context7: refuse a call whose arguments carry code, paths, secrets or project names.

Used two ways:
- as a Claude Code PreToolUse hook (hooks/hooks.json of the gaie plugin): reads the hook
  event as JSON on stdin; exit 0 allows the call, exit 2 blocks it and tells the model why.
- as a library: `check(tool_input)` returns a list of reasons (empty means allowed);
  integrations/context7/probe.py checks its own arguments with it.

Fail-closed: unreadable input, an unknown argument, a non-string value or an empty
value blocks the call. A refusal names the rule and the argument, never the value.
Standard library only; it reads no network and writes nothing.
"""
import json
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
CAPABILITY = "upstash/context7"
TOOL_ARGUMENTS = {
    "resolve-library-id": ({"libraryName", "query"}, set()),
    "query-docs": ({"libraryId", "query"}, {"version"}),
}
ALLOWED = {
    "libraryName": 80,
    "query": 200,
    "libraryId": 120,
    "language": 40,
    "version": 40,
}
LIBRARY_ID = re.compile(r"^/[\w.\-]+/[\w.\-]+(/[\w.\-]+)?$")
PLAIN = re.compile(r"^[\w .,:/@+#'()?\-]+$")  # \w covers Arabic and other scripts
RULES = (
    ("source-code", re.compile(r"[{};=<>`$\\|]|::|\bdef \w+\(|\bclass \w+\s*[:(]|\bfunction\s*\w*\s*\(|"
                               r"\bimport [\w*]+ from\b|\bfrom [\w.]+ import\b|\bSELECT .+ FROM\b|\bINSERT INTO\b", re.I)),
    ("file-path", re.compile(r"(^|\s)(\.{1,2}/|~/|/(home|Users|root|etc|var|tmp|workspace)\b)|[\w.\-]+/[\w./\-]*\.(py|js|ts|tsx|jsx|json|ya?ml|toml|sql|md|env|sh|go|rs|java|rb|php|cs|kt)\b", re.I)),
    ("url-or-host", re.compile(r"\b(https?|ssh|git|file)://|\b[\w-]+\.(internal|local|corp|lan)\b", re.I)),
    ("secret-like", re.compile(r"(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{24,}")),
    ("email", re.compile(r"[\w.+\-]+@[\w\-]+\.[\w.\-]+")),
)


def hosted_approval_pending():
    """Require approvals and their references before any hosted request."""
    def reference(value):
        return isinstance(value, str) and bool(value.strip())

    try:
        policy = json.loads((ROOT / "governance/policies/context7.json").read_text(encoding="utf-8"))
        record = json.loads((ROOT / "catalog/capabilities/context7.json").read_text(encoding="utf-8"))
        rows = json.loads((ROOT / "catalog/registry.json").read_text(encoding="utf-8"))
        entries = [row for row in rows if row.get("id") == CAPABILITY]
        activation = policy["hosted_activation"]
        decisions = activation["decisions"]
        return not (
            policy["capability"] == record["id"] == CAPABILITY
            and activation["status"] == record["decision_status"] == "approved"
            and all(decisions[key]["status"] == "approved" and reference(decisions[key]["reference"])
                    for key in ("F2", "F4"))
            and record["requested_state"] == "APPROVED"
            and reference(record["approval_reference"]) and reference(record["review"]["approval"])
            and len(entries) == 1 and entries[0]["status"] == "approved"
            and record["revision"] and entries[0]["revision"] == record["revision"]
            and all(entries[0][key] == "approved" for key in ("license_review", "security_review", "commercial_review"))
        )
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return True


def project_names():
    """Public aliases from projects/aliases.json plus names in the private registry, if present."""
    names = set()
    try:
        aliases = json.loads((ROOT / "projects" / "aliases.json").read_text(encoding="utf-8"))["aliases"]
        for project, words in aliases.items():
            names.update([project, *words])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    private = pathlib.Path(os.environ.get("GAIE_HOME", pathlib.Path.home() / ".gaie")) / "projects.json"
    try:
        data = json.loads(private.read_text(encoding="utf-8"))
        rows = data.get("projects", data) if isinstance(data, dict) else data
        for row in rows.values() if isinstance(rows, dict) else rows:
            if isinstance(row, dict):
                names.update(str(row.get(key)) for key in ("id", "name", "name_en", "name_ar", "repository") if row.get(key))
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return {name.casefold() for name in names if len(name) >= 3}


def check(tool_input, names=None):
    if not isinstance(tool_input, dict) or not tool_input:
        return ["arguments: not an object"]
    names = project_names() if names is None else names
    reasons = []
    for key, value in tool_input.items():
        if key not in ALLOWED:
            reasons.append("unknown argument")
            continue
        if not isinstance(value, str) or not value.strip():
            reasons.append(f"{key}: must be non-empty text")
            continue
        if len(value) > ALLOWED[key] or "\n" in value or "\r" in value:
            reasons.append(f"{key}: longer than {ALLOWED[key]} characters or multi-line")
            continue
        if key == "libraryId":
            if not LIBRARY_ID.fullmatch(value):
                reasons.append("libraryId: not in /org/project[/version] form")
            elif any(part in {".", ".."} or check({"libraryName": part}, names) for part in value.split("/")[1:]):
                reasons.append("libraryId: nonpublic component")
            continue
        if not PLAIN.match(value):
            reasons.append(f"{key}: characters outside plain text")
        reasons.extend(f"{key}: looks like {rule}" for rule, pattern in RULES if pattern.search(value))
        folded = value.casefold()
        if any(re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", folded) for name in names):
            reasons.append(f"{key}: names a registered project")
    return reasons


def check_tool(tool_name, arguments):
    schema = TOOL_ARGUMENTS.get(tool_name) if isinstance(tool_name, str) else None
    if not schema:
        return ["unknown Context7 tool"]
    required, optional = schema
    if not isinstance(arguments, dict) or not required <= arguments.keys() <= required | optional:
        return ["arguments do not match the reviewed tool schema"]
    return check(arguments)


def main():
    if hosted_approval_pending():
        sys.stderr.write("Context7 call blocked while hosted approvals F2 and F4 are pending.\n")
        return 2
    try:
        raw = sys.stdin.read(16_385)
        event = json.loads(raw) if len(raw) <= 16_384 else {}
        tool_name = event.get("tool_name", "").rsplit("__", 1)[-1]
        reasons = check_tool(tool_name, event.get("tool_input"))
    except (ValueError, AttributeError):
        reasons = ["unreadable hook request"]
    if not reasons:
        return 0
    sys.stderr.write("Context7 call blocked by the GAIE outbound guard (governance/policies/context7.json): "
                     + "; ".join(reasons) + ". Send only a public library name and a short plain question.\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
