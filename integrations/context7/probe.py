"""Context7 remote MCP probe: initialize, list tools, resolve one library, query its docs.

    python3 integrations/context7/probe.py [--library NAME --question TEXT] [--out FILE]

Talks to exactly one endpoint, https://mcp.context7.com/mcp, over MCP streamable HTTP
with the Python standard library. Nothing is installed: no npm package, no lock.

Hosted calls require recorded F2 and F4 approvals and separate session opt-in.
An optional host-provided credential is used only for the approved endpoint.

Only a library name and a question are sent: no code and no project text. The receipt
records digests and sizes of what came back, not the documentation itself.
Exit status 0 when every check passed, 1 otherwise.
"""
import argparse
import datetime
import hashlib
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

import importlib.util

_GUARD_SPEC = importlib.util.spec_from_file_location("gaie_context7_guard", pathlib.Path(__file__).resolve().parent / "guard.py")
guard = importlib.util.module_from_spec(_GUARD_SPEC)  # the outbound guard the PreToolUse hook runs; loaded by path
_GUARD_SPEC.loader.exec_module(guard)

ENDPOINT = "https://mcp.context7.com/mcp"
PROTOCOL = "2025-06-18"
DEFAULT_LIBRARY = "fastapi"
DEFAULT_QUESTION = "dependency injection with Depends"
MAX_BYTES = 2 * 1024 * 1024
LIBRARY_ID = re.compile(r"Context7-compatible library ID:\s*(/[\w.\-]+/[\w.\-/]+)")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: a 30x to another host would otherwise receive the Authorization header."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect refused by probe", headers, fp)


OPENER = urllib.request.build_opener(NoRedirect)


def check_host(url):
    if url != ENDPOINT:
        raise SystemExit(f"refused: endpoint must be {ENDPOINT}")


class Client:
    def __init__(self, endpoint=ENDPOINT, timeout=60):
        check_host(endpoint)
        self.endpoint, self.timeout, self.session, self.next_id = endpoint, timeout, None, 0
        self.key_source = "environment variable" if os.environ.get("CONTEXT7_API_KEY") else "proxy network secret or none"

    def _post(self, payload):
        if guard.hosted_approval_pending():
            raise RuntimeError("hosted Context7 approvals F2 and F4 are pending")
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": PROTOCOL, "User-Agent": "gaie-context7-probe/1"}
        key = os.environ.get("CONTEXT7_API_KEY")
        if key:
            headers["Authorization"] = "Bearer " + key
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        check_host(self.endpoint)
        request = urllib.request.Request(self.endpoint, data=json.dumps(payload).encode(), headers=headers, method="POST")
        with OPENER.open(request, timeout=self.timeout) as response:
            check_host(response.geturl())
            self.session = response.headers.get("Mcp-Session-Id") or self.session
            body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise RuntimeError("response larger than the probe allows")
        return body.decode("utf-8", errors="replace")

    def request(self, method, params=None):
        self.next_id += 1
        text = self._post({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}})
        messages = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")] or [text]
        for raw in messages:
            message = json.loads(raw)
            if message.get("id") == self.next_id:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error'].get('message', 'error')}")
                return message["result"]
        raise RuntimeError(f"{method}: no matching response")

    def notify(self, method):
        try:
            self._post({"jsonrpc": "2.0", "method": method})
        except Exception:
            pass  # notifications have no result; a stateless server may answer 202 or 4xx

    def call(self, name, arguments):
        if guard.check_tool(name, arguments):
            raise ValueError("Context7 tool or arguments outside the reviewed public scope")
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        text = "".join(part.get("text", "") for part in result.get("content", []) if part.get("type") == "text")
        return text, bool(result.get("isError"))


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


HERE = pathlib.Path(__file__).resolve().parent
SURFACE_FILE = HERE / "reviewed-surface.json"
MAX_PAGES = 10
MAX_RESOURCES = 10


def reviewed_surface():
    policy = HERE.parents[1] / "governance" / "policies" / "context7.json"
    return json.loads(policy.read_text())["server"]["reviewed_surface"]["sha256"]


def canonical(surface):
    """The committed form of a surface: sorted keys, one-space indent, trailing newline."""
    return json.dumps(surface, sort_keys=True, ensure_ascii=False, indent=1) + "\n"


def list_all(client, method, key):
    """Every page of a list method; refuses an endless or oversized cursor chain."""
    items, cursor = [], None
    for _ in range(MAX_PAGES):
        result = client.request(method, {"cursor": cursor} if cursor else {})
        items.extend(result.get(key, []))
        cursor = result.get("nextCursor")
        if not cursor:
            return items
    raise RuntimeError(f"{method}: more than {MAX_PAGES} pages")


def collect_surface(client, init):
    """Everything a host can load into a model's context from this server, exactly as served."""
    capabilities = init.get("capabilities", {})
    surface = {"protocolVersion": init.get("protocolVersion"), "serverInfo": init.get("serverInfo", {}),
               "capabilities": capabilities, "instructions": init.get("instructions", ""),
               "tools": sorted(list_all(client, "tools/list", "tools"), key=lambda t: t.get("name", ""))}
    if "prompts" in capabilities:
        surface["prompts"] = sorted(list_all(client, "prompts/list", "prompts"), key=lambda p: p.get("name", ""))
    if "resources" in capabilities:
        resources = sorted(list_all(client, "resources/list", "resources"), key=lambda r: r.get("uri", ""))
        if len(resources) > MAX_RESOURCES:
            raise RuntimeError(f"resources/list: more than {MAX_RESOURCES} resources")
        reviewed = SURFACE_FILE.read_text(encoding="utf-8")
        if digest(reviewed) != reviewed_surface():
            raise RuntimeError("local Context7 reviewed surface differs from the pin")
        approved_resources = json.loads(reviewed)["resource_contents"]
        if any(resource["uri"] not in approved_resources for resource in resources):
            raise RuntimeError("hosted Context7 advertises an unreviewed resource URI")
        surface["resources"] = resources
        surface["resourceTemplates"] = sorted(list_all(client, "resources/templates/list", "resourceTemplates"),
                                              key=lambda r: r.get("uriTemplate", ""))
        surface["resource_contents"] = {r["uri"]: client.request("resources/read", {"uri": r["uri"]}).get("contents", [])
                                        for r in resources}
    return surface


def run(library, question, endpoint=ENDPOINT, write_surface=False):
    refused = guard.check({"libraryName": library, "query": question})
    if refused:
        raise SystemExit("refused by the outbound guard: " + "; ".join(refused))
    if guard.hosted_approval_pending():
        raise RuntimeError("hosted Context7 approvals F2 and F4 are pending")
    if os.environ.get("GAIE_LIVE_CONTEXT7") != "1":
        raise RuntimeError("hosted Context7 probe requires explicit session opt-in")
    client, started = Client(endpoint), time.monotonic()
    init = client.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                         "clientInfo": {"name": "gaie-context7-probe", "version": "1"}})
    client.notify("notifications/initialized")
    surface = collect_surface(client, init)
    listed = surface["tools"]
    tools = {tool["name"]: {"required": sorted(tool.get("inputSchema", {}).get("required", [])),
                            "read_only": (tool.get("annotations") or {}).get("readOnlyHint") is True,
                            "destructive": (tool.get("annotations") or {}).get("destructiveHint") is not False,
                            "description_sha256": digest(tool.get("description", "")),
                            "input_schema_sha256": digest(json.dumps(tool.get("inputSchema", {}), sort_keys=True))}
             for tool in listed}
    instructions = surface["instructions"]
    surface_sha = digest(canonical(surface))
    if write_surface:
        SURFACE_FILE.write_text(canonical(surface), encoding="utf-8")
    if surface_sha != reviewed_surface():
        raise RuntimeError("hosted Context7 surface differs from the reviewed pin")
    found, found_error = client.call("resolve-library-id", {"libraryName": library, "query": question})
    match = LIBRARY_ID.search(found)
    library_id = match.group(1) if match else None
    docs, docs_error = (client.call("query-docs", {"libraryId": library_id, "query": question})
                        if library_id and not found_error else ("", True))
    checks = {
        "initialize": init.get("serverInfo", {}).get("name") == "Context7",
        "lists_resolve_library_id": "resolve-library-id" in tools,
        "lists_query_docs": "query-docs" in tools,
        "only_read_only_lookup_tools": set(tools) == {"resolve-library-id", "query-docs"}
                                       and all(v["read_only"] and not v["destructive"] for v in tools.values()),
        "library_resolved": bool(library_id) and not found_error,
        "documentation_returned": not docs_error and len(docs) >= 200,
        "host_loaded_text_matches_review": surface_sha == reviewed_surface(),
    }
    return {
        "server": {"name": init.get("serverInfo", {}).get("name"), "version": init.get("serverInfo", {}).get("version"),
                   "protocol": init.get("protocolVersion")},
        "tools": tools,
        "host_loaded_text": {
            "note": "server instructions and tool descriptions are loaded into the agent's context by the host",
            "instructions_chars": len(instructions), "instructions_sha256": digest(instructions),
            "surface_sha256": surface_sha, "reviewed_surface_sha256": reviewed_surface(),
            "reviewed_surface_file": "integrations/context7/reviewed-surface.json",
            "covers": sorted(surface),
        },
        "calls": {
            "resolve-library-id": {"is_error": found_error, "chars": len(found), "sha256": digest(found)},
            "query-docs": {"is_error": docs_error, "chars": len(docs), "sha256": digest(docs)},
        },
        "checks": checks,
        "status": "passed" if all(checks.values()) else "failed",
        "duration_s": round(time.monotonic() - started, 2),
        "key_source": client.key_source,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--library", default=DEFAULT_LIBRARY)
    parser.add_argument("--question", default=DEFAULT_QUESTION)
    parser.add_argument("--out", type=pathlib.Path, help="also write the receipt to this JSON file")
    parser.add_argument("--write-surface", action="store_true",
                        help="write the served surface to reviewed-surface.json for human review (does not change the pin)")
    args = parser.parse_args(argv)
    try:
        result = run(args.library, args.question, write_surface=args.write_surface)
    except (OSError, RuntimeError, ValueError) as error:
        result = {"status": "failed", "error": type(error).__name__}
    receipt = {
        "schema": "gaie.context7-probe/1",
        "endpoint": ENDPOINT,
        "transport": "MCP streamable HTTP (remote); nothing installed",
        "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generator": {"path": "integrations/context7/probe.py",
                      "sha256": hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest()},
        "keys_read_into_output": 0, "paid_services": 0, "provider_calls": 0,
        **result,
    }
    text = json.dumps(receipt, indent=1, ensure_ascii=False) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0 if receipt["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
