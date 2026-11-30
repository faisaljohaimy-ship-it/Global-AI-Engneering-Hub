"""Read-only capability and alternate inventory. No installation or tool execution.

PATH/package presence is not version approval, native-host access, a model server,
or project success. This inventory cannot grant an alternate permission to execute.
"""

import importlib.metadata
import json
import pathlib
import re
import shutil
import urllib.parse

from .orchestration import load_json

ROOT = pathlib.Path(__file__).resolve().parents[1]
IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9._-]{0,79}")
KINDS = {"binary", "python-package", "service", "standard", "workflow"}


def validate(manifest):
    if not isinstance(manifest, dict) or set(manifest) != {"schema_version", "tools", "capabilities"} or type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1:
        raise ValueError("Invalid toolchain manifest")
    tools, capabilities = manifest["tools"], manifest["capabilities"]
    if not isinstance(tools, list) or not 1 <= len(tools) <= 100 or not isinstance(capabilities, list) or not 1 <= len(capabilities) <= 30:
        raise ValueError("Bounded toolchain lists required")
    ids = set()
    for row in tools:
        if not isinstance(row, dict) or set(row) != {"id", "name", "kind", "probe", "source", "catalog_id"}:
            raise ValueError("Unknown tool fields; no commands or credentials are accepted")
        identifier = row["id"]
        if not isinstance(identifier, str) or not IDENTIFIER.fullmatch(identifier) or identifier in ids:
            raise ValueError("Invalid or duplicate tool")
        if not isinstance(row["name"], str) or not 1 <= len(row["name"]) <= 80 or any(ord(char) < 32 for char in row["name"]):
            raise ValueError("Invalid tool name")
        if not isinstance(row["kind"], str) or row["kind"] not in KINDS:
            raise ValueError("Invalid presence probe")
        probe = row["probe"]
        if row["kind"] in {"binary", "python-package"}:
            if not isinstance(probe, str) or not IDENTIFIER.fullmatch(probe):
                raise ValueError("Probe is a package/binary name, never a path or command")
        elif probe is not None:
            raise ValueError("Remote access cannot be inferred from a local probe")
        source = row["source"]
        if not isinstance(source, str) or not source.startswith("https://") or len(source) > 300 or any(ord(char) <= 32 for char in source):
            raise ValueError("Official source URL required")
        parsed = urllib.parse.urlsplit(source)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment
                or parsed.port not in {None, 443} or "%" in parsed.netloc or "\\" in source):
            raise ValueError("Source URL must not contain credentials or private parameters")
        if row["catalog_id"] is not None and (not isinstance(row["catalog_id"], str) or len(row["catalog_id"]) > 160):
            raise ValueError("Invalid existing catalog reference")
        ids.add(identifier)
    seen = set()
    for row in capabilities:
        if not isinstance(row, dict) or set(row) != {"id", "primary", "alternates", "condition"}:
            raise ValueError("Invalid capability fields")
        if not isinstance(row["id"], str) or not IDENTIFIER.fullmatch(row["id"]) or row["id"] in seen:
            raise ValueError("Invalid or duplicate capability")
        if not isinstance(row["primary"], str) or not isinstance(row["alternates"], list) or len(row["alternates"]) > 8:
            raise ValueError("Invalid alternatives")
        options = [row["primary"], *row["alternates"]]
        if any(not isinstance(item, str) or item not in ids for item in options) or len(set(options)) != len(options):
            raise ValueError("Unknown or repeated alternate")
        if not isinstance(row["condition"], str) or not 1 <= len(row["condition"]) <= 600:
            raise ValueError("Compatibility condition required")
        seen.add(row["id"])
    return True


def readiness(manifest=None, *, capability=None, which=None, package_version=None):
    """Observe availability without executing binaries, importing packages, or networking."""
    if manifest is None:
        manifest = load_json((ROOT / "integrations/ACCELERATION.json").read_bytes())
    validate(manifest)
    capabilities = manifest["capabilities"]
    if capability is not None:
        capabilities = [row for row in capabilities if row["id"] == capability]
        if not capabilities:
            raise ValueError("Unknown capability")
    which = shutil.which if which is None else which
    package_version = importlib.metadata.version if package_version is None else package_version
    wanted = {item for row in capabilities for item in [row["primary"], *row["alternates"]]}
    rows = []
    for row in manifest["tools"]:
        if row["id"] not in wanted:
            continue
        status, version = "requires-host-verification", None
        if row["kind"] == "binary":
            status = "binary-present" if which(row["probe"]) else "not-found"
        elif row["kind"] == "python-package":
            try:
                version = package_version(row["probe"])
                status = "package-present"
            except importlib.metadata.PackageNotFoundError:
                status = "not-found"
        rows.append({"id": row["id"], "name": row["name"], "presence": status,
                     "observed_package_version": version, "source": row["source"],
                     "catalog_id": row["catalog_id"], "project_verified": False})
    return {"schema_version": 1, "tools": rows, "capabilities": capabilities,
            "tool_executions": 0, "provider_calls": 0, "installations": 0,
            "automatic_fallback_enabled": False,
            "boundary": "Primary and alternate are evaluation preferences. Presence does not prove a reviewed revision, authenticated account, compatible task or execution authority. Verify the existing project's capability before switching."}
