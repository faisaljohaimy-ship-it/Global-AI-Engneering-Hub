"""Verify bounded SPDX 2.3 document identity and Syft-normalized package coordinates offline."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile


VERSION = "1.57.2"
SCHEMA = "16.1.13"
BINARY_BYTES = 92_213_408
BINARY_SHA256 = "17cc40c1e40dbfdeb8c84b6d9928909bceb793f22e8a8023ef408625f1d96ec5"
MAX_DOCUMENT = 256 * 1024


def open_regular(path, limit):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    file = os.fdopen(os.open(path, flags), "rb")
    info = os.fstat(file.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        file.close()
        raise ValueError("Expected a regular file within its byte limit.")
    return file


def unique_keys(entries):
    result = {}
    for key, value in entries:
        if key in result:
            raise ValueError("Duplicate JSON field in SPDX document.")
        result[key] = value
    return result


def short(value, limit=128):
    return isinstance(value, str) and 0 < len(value) <= limit and all(character.isprintable() for character in value)


def coordinates(document):
    if (not isinstance(document, dict) or document.get("spdxVersion") != "SPDX-2.3"
            or document.get("SPDXID") != "SPDXRef-DOCUMENT" or document.get("dataLicense") != "CC0-1.0"
            or document.get("externalDocumentRefs") or not short(document.get("name"))):
        raise ValueError("Expected a local SPDX 2.3 JSON document without external document references.")
    namespace = document.get("documentNamespace")
    info, packages = document.get("creationInfo"), document.get("packages")
    if not short(namespace, 256) or not isinstance(info, dict) or not short(info.get("created")):
        raise ValueError("SPDX document namespace and creation metadata are required.")
    creators = info.get("creators")
    if not isinstance(creators, list) or not 1 <= len(creators) <= 16 or not all(map(short, creators)):
        raise ValueError("SPDX creation metadata must declare its creators.")
    if not isinstance(packages, list) or not 1 <= len(packages) <= 128:
        raise ValueError("Expected between one and 128 explicit packages.")
    result, ids, purls = set(), set(), set()
    for row in packages:
        if not isinstance(row, dict) or not all(short(row.get(key)) for key in ("name", "versionInfo", "SPDXID")):
            raise ValueError("Every package needs a name, version and SPDX identifier.")
        refs = row.get("externalRefs")
        if not isinstance(refs, list) or not all(isinstance(ref, dict) for ref in refs):
            raise ValueError("Every package must declare a package URL.")
        urls = [ref.get("referenceLocator") for ref in refs if ref.get("referenceType") == "purl"
                and ref.get("referenceCategory") == "PACKAGE-MANAGER"]
        if len(urls) != 1 or not short(urls[0], 256) or not urls[0].startswith("pkg:"):
            raise ValueError("Every package must declare exactly one package URL.")
        if row["SPDXID"] in ids or urls[0] in purls:
            raise ValueError("Duplicate package identity in SPDX document.")
        ids.add(row["SPDXID"])
        purls.add(urls[0])
        result.add((row["name"], row["versionInfo"], urls[0]))
    return namespace, result


def convert(binary, data):
    bwrap = shutil.which("bwrap", path=os.defpath)
    if bwrap is None:
        raise ValueError("Bubblewrap is required for the empty offline filesystem.")
    with open_regular(binary, BINARY_BYTES) as executable, tempfile.NamedTemporaryFile(prefix="f1-spdx-") as snapshot:
        info = os.fstat(executable.fileno())
        if (info.st_size != BINARY_BYTES or info.st_mode & 0o222
                or hashlib.file_digest(executable, "sha256").hexdigest() != BINARY_SHA256):
            raise ValueError("Expected the exact reviewed read-only Syft executable.")
        snapshot.write(data)
        snapshot.flush()
        exe_fd, data_fd = executable.fileno(), snapshot.fileno()
        result = subprocess.run(
            [bwrap, "--die-with-parent", "--unshare-all", "--new-session", "--clearenv", "--tmpfs", "/",
             "--dev", "/dev", "--dir", "/tool", "--dir", "/input", "--dir", "/home", "--tmpfs", "/tmp",
             "--ro-bind", f"/proc/self/fd/{exe_fd}", "/tool/syft",
             "--ro-bind", f"/proc/self/fd/{data_fd}", "/input/inventory.spdx.json", "--chdir", "/input",
             "--setenv", "HOME", "/home", "--setenv", "SYFT_CHECK_FOR_APP_UPDATE", "false",
             "/tool/syft", "convert", "/input/inventory.spdx.json", "-o", "syft-json"],
            cwd="/", env={"PATH": os.defpath}, pass_fds=(exe_fd, data_fd), timeout=15, check=False, capture_output=True,
        )
    if result.returncode:
        raise ValueError("The isolated Syft SPDX conversion failed.")
    normalized = json.loads(result.stdout)
    items = normalized["artifacts"]
    if normalized["schema"]["version"] != SCHEMA or not isinstance(items, list) or len(items) > 128:
        raise ValueError("Unexpected Syft normalized inventory schema.")
    output = {(item["name"], item["version"], item["purl"]) for item in items}
    if len(output) != len(items):
        raise ValueError("Syft conversion produced duplicate package coordinates.")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--syft", type=Path, required=True)
    parser.add_argument("--sha256", required=True, help="Independently expected document SHA-256")
    parser.add_argument("--namespace", required=True, help="Independently expected SPDX document namespace")
    parser.add_argument("inventory", type=Path)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        source = workspace / args.inventory
        parent = source.parent.resolve(strict=True)
        if args.inventory.is_absolute() or not parent.is_relative_to(workspace) or source.suffix != ".json":
            raise ValueError("Expected a relative SPDX JSON input within the approved workspace.")
        if not re.fullmatch(r"[a-f0-9]{64}", args.sha256) or not short(args.namespace, 256):
            raise ValueError("Expected a SHA-256 digest and a bounded SPDX document namespace.")
        with open_regular(parent / source.name, MAX_DOCUMENT) as file:
            data = file.read(MAX_DOCUMENT + 1)
        if len(data) > MAX_DOCUMENT:
            raise ValueError("SPDX document exceeded its byte limit.")
        observed_hash = hashlib.sha256(data).hexdigest()
        namespace, expected = coordinates(json.loads(data, object_pairs_hook=unique_keys))
        provenance_matched = observed_hash == args.sha256 and namespace == args.namespace
        preserved = convert(args.syft, data) == expected if provenance_matched else None
    except (OSError, ValueError, RecursionError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    accepted = provenance_matched and preserved is True
    print(json.dumps({"matched": accepted, "input_sha256": observed_hash, "namespace": namespace,
                      "provenance_matched": provenance_matched, "coordinates_preserved": preserved,
                      "package_count": len(expected), "syft_version": VERSION}, sort_keys=True))
    return 0 if accepted else 1


if __name__ == "__main__":
    raise SystemExit(main())
