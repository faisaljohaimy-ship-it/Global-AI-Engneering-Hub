"""Check one bounded UTF-8 source against a CPython feature-version grammar.

SPDX-License-Identifier: MIT
"""

import argparse
import ast
import hashlib
import json
from pathlib import Path
import resource
import sys

MAX_SOURCE_BYTES = 65_536
TARGET_VERSIONS = {f"3.{minor}": (3, minor) for minor in range(9, 14)}
PARSER = "/usr/bin/python3.13"
LOCK = Path(__file__).with_name("runtime-lock.json")


def tighten_limit(kind, ceiling):
    soft, hard = resource.getrlimit(kind)
    new_hard = min(ceiling, hard) if hard != resource.RLIM_INFINITY else ceiling
    new_soft = min(new_hard, soft) if soft != resource.RLIM_INFINITY else new_hard
    resource.setrlimit(kind, (new_soft, new_hard))


def verified_runtime():
    data = json.loads(LOCK.read_bytes())
    installation = data["installed"]
    if (sys.implementation.name != "cpython" or list(sys.version_info[:3]) != installation["version"]
            or Path(sys.executable).resolve() != Path(PARSER) or not sys.flags.isolated or not sys.flags.no_site
            or sys.pycache_prefix != "/empty-bytecode"):
        return None
    for filename, digest in installation["files"].items():
        with open(filename, "rb") as artifact:
            if hashlib.file_digest(artifact, "sha256").hexdigest() != digest:
                return None
    return installation["source_version"]


def check(raw, target):
    if len(raw) > MAX_SOURCE_BYTES:
        return {"status": "refused", "reason": "source-byte-limit"}, 2
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return {"status": "refused", "reason": "source-is-not-utf8"}, 2
    if "\0" in text:
        return {"status": "refused", "reason": "source-contains-null"}, 2
    try:
        ast.parse(text, filename="<stdin>", mode="exec", feature_version=TARGET_VERSIONS[target])
    except SyntaxError as error:
        return {"status": "incompatible-syntax", "line": error.lineno, "column": error.offset}, 1
    except (MemoryError, RecursionError):
        return {"status": "refused", "reason": "parser-resource-limit"}, 2
    return {"status": "compatible-syntax"}, 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", required=True, choices=TARGET_VERSIONS)
    args = parser.parse_args()
    runtime = None
    try:
        tighten_limit(resource.RLIMIT_CORE, 0)
        tighten_limit(resource.RLIMIT_AS, 512 * 1024 * 1024)
        tighten_limit(resource.RLIMIT_CPU, 2)
        runtime = verified_runtime()
    except (KeyError, OSError, ValueError):
        pass
    if runtime is None:
        result, status = {"status": "refused", "reason": "runtime-pin-mismatch"}, 2
    else:
        result, status = check(sys.stdin.buffer.read(MAX_SOURCE_BYTES + 1), args.target)
    print(json.dumps({"schema": "gaie.cpython-syntax-compat/1", "target": args.target,
                      "debian_runtime": runtime, **result}, ensure_ascii=True))
    return status


if __name__ == "__main__":
    sys.exit(main())
