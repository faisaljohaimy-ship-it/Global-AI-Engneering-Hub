"""Compare two YAML configurations with explicit top-level exceptions."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import subprocess


VERSION = "4.54.3"
BINARY_SHA256 = "129534601871538efe0ba4c5e62a34fb1d5f469bcb975c4fddeb467d82974973"
MAX_BYTES = 128 * 1024
PRESENT_TAGS = '{"value": ., "nodes": [... | {"path": path, "tag": tag, "key": is_key}]}'


def unique_mapping(pairs):
    mapping = dict(pairs)
    if len(mapping) != len(pairs):
        raise ValueError("duplicate mapping keys are ambiguous")
    return mapping


def normalize(binary, workspace, entry):
    if entry.is_absolute():
        raise ValueError("entry must be relative to the authorized workspace")
    source = (workspace / entry).resolve(strict=True)
    if not source.is_relative_to(workspace) or not source.is_file() or source.suffix not in {".yaml", ".yml"}:
        raise ValueError("entry must be YAML inside the authorized workspace")
    with source.open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("YAML file exceeds 128 KiB")
    raw.decode("utf-8")

    command = [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", str(binary), "/tool/yq",
        "/tool/yq", "eval", "--security-disable-env-ops", "--security-disable-file-ops",
        "--input-format=yaml", "--output-format=json", "--indent=0", PRESENT_TAGS, "-",
    ]
    run = subprocess.run(command, cwd="/", input=raw, capture_output=True, timeout=10, check=False)
    if run.returncode:
        raise ValueError(f"the isolated yq parser failed (exit {run.returncode})")
    document = json.loads(run.stdout, object_pairs_hook=unique_mapping)
    parsed = document["value"]
    if not isinstance(parsed, dict):
        raise ValueError("each YAML file must contain one mapping")
    tags = {section: [] for section in parsed}
    for node in document["nodes"]:
        path = node["path"]
        if not path:
            if node["tag"] != "!!map":
                raise ValueError("each YAML file must contain one ordinary mapping")
            continue
        section = path[0]
        string_key = len(path) != 1 or not node["key"] or node["tag"] == "!!str"
        if not isinstance(section, str) or section not in tags or not string_key:
            raise ValueError("top-level YAML section keys must be strings")
        tags[section].append(json.dumps(node, sort_keys=True))
    return {
        key: (json.dumps(value, sort_keys=True, allow_nan=False), tuple(sorted(tags[key])))
        for key, value in parsed.items()
    }


def review(binary, workspace, baseline, candidate, allowed):
    with binary.open("rb") as handle:
        if file_digest(handle, "sha256").hexdigest() != BINARY_SHA256:
            raise ValueError("yq executable does not match the reviewed Linux x86_64 build")
    before = normalize(binary, workspace, baseline)
    after = normalize(binary, workspace, candidate)
    all_sections = before.keys() | after.keys()
    if allowed - all_sections:
        raise ValueError("an allowed section is absent from both files")
    changed = [key for key in sorted(all_sections) if before.get(key) != after.get(key)]
    return {"changed_sections": changed, "unexpected_sections": [key for key in changed if key not in allowed]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--allow", action="append", default=[], help="top-level section permitted to differ")
    args = parser.parse_args()
    try:
        result = review(args.binary.resolve(strict=True), args.workspace.resolve(strict=True),
                        args.baseline, args.candidate, set(args.allow))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    passed = not result["unexpected_sections"]
    print(json.dumps({"status": "passed" if passed else "parity-findings", "version": VERSION, **result}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
