#!/usr/bin/env python3
"""Expose the two approved Context7 lookups to Codex through local stdio."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engineering_os import master_docs

ENDPOINT = "https://mcp.context7.com/mcp"
CAPABILITY = "upstash/context7"
CREDENTIAL_ENV = "GAIE_CODEX_CONTEXT7_TOKEN"
FREE_TIER = "GAIE_CODEX_CONTEXT7_FREE_TIER"
MAX_LINE = 16_384
MAX_IDS = 128
MAX_TEXT = 262_144
LOCAL_LIMIT = 1_048_576
TOOLS = {
    "resolve-library-id": ("Resolve a public library's Context7 ID.", ("libraryName", "query"), ()),
    "query-docs": ("Find third-party documentation for a library resolved by this session.",
                   ("libraryId", "query"), ("version",)),
}


class Refused(ValueError):
    """The request is outside the authorized documentation scope."""


def _bounded(root, relative):
    state, _, content = master_docs._read(root, relative, LOCAL_LIMIT)
    if state != "present":
        raise Refused("required shared source is unavailable")
    return content


def _json(root, relative):
    return json.loads(_bounded(root, relative), object_pairs_hook=master_docs._pairs)


def _shared(root):
    policy = _json(root, "governance/policies/context7.json")
    gate = policy.get("hosted_activation", {})
    decisions = gate.get("decisions", {})
    if gate.get("status") != "approved" or any(
        decisions.get(item, {}).get("status") != "approved" or not decisions.get(item, {}).get("reference")
        for item in ("F2", "F4")
    ):
        raise Refused("shared hosted approval is pending")
    approval = _json(root, "catalog/capabilities/context7.json")
    registrations = [row for row in _json(root, "catalog/registry.json") if row["id"] == CAPABILITY]
    server = policy["server"]
    surface_path = "integrations/context7/reviewed-surface.json"
    guard_path = "integrations/context7/guard.py"
    probe_path = "integrations/context7/probe.py"
    surface = _bounded(root, surface_path)
    aliases = _json(root, "projects/aliases.json")["aliases"]
    if (policy["capability"] != CAPABILITY or approval["id"] != CAPABILITY
            or approval["requested_state"] != "APPROVED" or len(registrations) != 1
            or registrations[0]["status"] != "approved" or registrations[0]["revision"] != approval["revision"]
            or any(registrations[0][key] != "approved"
                   for key in ("license_review", "security_review", "commercial_review"))
            or server["endpoint"] != ENDPOINT or server["tools"] != list(TOOLS)
            or server["reviewed_surface"]["file"] != surface_path
            or server["reviewed_surface"]["sha256"] != hashlib.sha256(surface).hexdigest()
            or server["outbound_guard"]["module"] != guard_path
            or not isinstance(aliases, dict) or not aliases
            or any(not isinstance(words, list) or not all(isinstance(word, str) for word in words)
                   for words in aliases.values())):
        raise Refused("shared approval or reviewed surface is unavailable")
    _bounded(root, guard_path)
    _bounded(root, probe_path)
    spec = importlib.util.spec_from_file_location("gaie_context7_probe", root / probe_path)
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    if probe.guard.hosted_approval_pending():
        raise Refused("shared hosted approval is pending")
    if probe.ENDPOINT != ENDPOINT:
        raise Refused("shared endpoint differs from the approved endpoint")
    reviewed = json.loads(surface, object_pairs_hook=master_docs._pairs)
    return probe, server["reviewed_surface"]["sha256"], frozenset(reviewed.get("resource_contents", {}))


def _local_tools():
    return [{
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": {key: {"type": "string"} for key in (*required, *optional)},
            "required": list(required),
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True},
    } for name, (description, required, optional) in TOOLS.items()]


class SurfaceReader:
    """Limit the shared metadata collector to reviewed resource identifiers."""

    LIST_METHODS = {"tools/list", "prompts/list", "resources/list", "resources/templates/list"}

    def __init__(self, client, resources):
        self.client = client
        self.resources = resources

    def request(self, method, params=None):
        if method == "resources/read":
            if not isinstance(params, dict) or params.keys() != {"uri"} or params["uri"] not in self.resources:
                raise Refused("the hosted resource requires review")
        elif method not in self.LIST_METHODS:
            raise Refused("method outside the reviewed hosted surface")
        return self.client.request(method, params)


class Lookup:
    def __init__(self, probe, approved_digest, approved_resources=()):
        self.probe = probe
        self.approved_digest = approved_digest
        self.approved_resources = approved_resources
        self.client = None
        self.library_ids = set()

    def _connect(self):
        client = self.probe.Client(ENDPOINT, timeout=8)
        initial = client.request("initialize", {"protocolVersion": self.probe.PROTOCOL, "capabilities": {},
                                                   "clientInfo": {"name": "gaie-codex-context7", "version": "1"}})
        client.notify("notifications/initialized")
        surface = self.probe.collect_surface(SurfaceReader(client, self.approved_resources), initial)
        if self.probe.digest(self.probe.canonical(surface)) != self.approved_digest:
            raise Refused("the hosted Context7 surface requires review")
        self.client = client

    def _public_id(self, library_id, names):
        guard = self.probe.guard
        return (not guard.check({"libraryId": library_id}, names)
                and all(piece not in {".", ".."} and not guard.check({"libraryName": piece}, names)
                        for piece in library_id.split("/")[1:]))

    def call(self, params):
        name, args = params.get("name"), params.get("arguments")
        if not isinstance(name, str) or name not in TOOLS or not isinstance(args, dict):
            raise Refused("tool or arguments outside the local documentation scope")
        _, required, optional = TOOLS[name]
        names = self.probe.guard.project_names()
        if (not set(required) <= args.keys() <= {*required, *optional}
                or self.probe.guard.check(args, names)
                or (name == "query-docs" and (args["libraryId"] not in self.library_ids
                                             or not self._public_id(args["libraryId"], names)))):
            raise Refused("lookup needs public arguments and an ID resolved by this session")
        if self.client is None:
            self._connect()
        text, failed = self.client.call(name, args)
        if failed or len(text) > MAX_TEXT:
            raise Refused("the Context7 lookup was unsuccessful")
        if name == "resolve-library-id":
            for match in self.probe.LIBRARY_ID.finditer(text):
                if len(self.library_ids) >= MAX_IDS:
                    break
                candidate = match.group(1)
                if self._public_id(candidate, names):
                    self.library_ids.add(candidate)
        return {"content": [{"type": "text", "text": "External documentation reference:\n" + text}]}


def dispatch(request, lookup):
    method = request.get("method")
    if method == "initialize":
        return {"protocolVersion": lookup.probe.PROTOCOL, "capabilities": {"tools": {}},
                "serverInfo": {"name": "gaie-codex-context7", "version": "1"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": _local_tools()}
    if method == "tools/call" and isinstance(request.get("params"), dict):
        return lookup.call(request["params"])
    raise Refused("MCP method is outside the documentation scope")


def serve(lookup, reader, writer):
    while line := reader.readline(MAX_LINE + 1):
        if len(line) > MAX_LINE:
            return 2
        request_id = None
        try:
            request = json.loads(line, object_pairs_hook=master_docs._pairs)
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
                raise Refused("invalid request")
            if "id" not in request:
                continue  # MCP notifications have no reply and trigger no lookup.
            candidate_id = request["id"]
            if type(candidate_id) not in (int, str) or isinstance(candidate_id, str) and len(candidate_id) > 80:
                raise Refused("invalid request ID")
            request_id = candidate_id
            response = {"result": dispatch(request, lookup)}
        except Exception:
            response = {"error": {"code": -32000, "message": "Context7 request refused or unavailable."}}
        writer.write(json.dumps({"jsonrpc": "2.0", "id": request_id, **response}) + "\n")
        writer.flush()
    return 0


def main():
    try:
        shared = _shared(ROOT)
        if os.environ.get(FREE_TIER) != "1" or not os.environ.get(CREDENTIAL_ENV):
            raise Refused("explicit free-tier configuration required")
    except Exception:
        sys.stderr.write("Context7 unavailable. Verify the shared policy and Codex free-tier credential.\n")
        return 2
    # The shared client reads this process-local slot. Never fall back to a Claude key.
    os.environ["CONTEXT7_API_KEY"] = os.environ[CREDENTIAL_ENV]
    return serve(Lookup(*shared), sys.stdin.buffer, sys.stdout)


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
