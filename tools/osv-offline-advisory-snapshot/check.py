"""Classify explicitly selected package coordinates using a pinned two-record OSV snapshot."""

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
import zipfile


VERSION = "2.7.1"
BINARY_BYTES = 58_187_936
BINARY_SHA256 = "fb7dab19a8bd9bbe5c3189f09d4b7ee1820c9553a23bac202648a56efd2f6ee8"
RELEASE = {"PyPI": re.compile(r"[0-9]{1,8}(?:\.[0-9]{1,8}){1,2}"),
           "npm": re.compile(r"(?:0|[1-9][0-9]{0,7})(?:\.(?:0|[1-9][0-9]{0,7})){2}")}
SNAPSHOT = {
    ("PyPI", "idna"): ("GHSA-jjg7-2v4v-x38h", "PyPI-idna.json", "845ad418d6dc21cb6042374f4c0f83f1be81108b168bea1a4343f20107daf4e0"),
    ("npm", "semver"): ("GHSA-c2qf-rxjj-qqgw", "npm-semver.json", "8948e133ed06a623af688fca3d0495e99e0bb4a271a532df0ec634fa88b98188"),
}


def regular(path, limit):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    file = os.fdopen(os.open(path, flags), "rb")
    info = os.fstat(file.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        file.close()
        raise ValueError("Expected a regular file within its byte limit.")
    return file


def read(path, limit):
    with regular(path, limit) as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The input grew beyond its byte limit.")
    return data


def unique_keys(entries):
    result = {}
    for key, value in entries:
        if key in result:
            raise ValueError("Duplicate JSON field in package inventory.")
        result[key] = value
    return result


def coordinates(data):
    doc = json.loads(data, object_pairs_hook=unique_keys)
    if not isinstance(doc, dict) or set(doc) != {"packages"} or not isinstance(doc["packages"], list):
        raise ValueError("Expected a JSON list of package coordinates in packages.")
    found = set()
    ecosystems = set()
    for row in doc["packages"]:
        if (not isinstance(row, dict) or set(row) != {"ecosystem", "name", "version"}
                or not all(isinstance(value, str) for value in row.values())):
            raise ValueError("Expected ecosystem, name and version for every package.")
        ecosystem, name, version = row["ecosystem"], row["name"], row["version"]
        if (ecosystem, name) not in SNAPSHOT or not RELEASE[ecosystem].fullmatch(version):
            raise ValueError("Package is outside the pinned advisory snapshot or version scope.")
        if ecosystem in ecosystems:
            raise ValueError("Provide exactly one package for each pinned ecosystem.")
        ecosystems.add(ecosystem)
        found.add((ecosystem, name, version))
    if ecosystems != {key[0] for key in SNAPSHOT}:
        raise ValueError("Provide one package for each pinned ecosystem.")
    return found


def write_fixture(folder, input_coordinates, advisory_home):
    components = [{"type": "library", "name": name, "version": version, "purl": f"pkg:{ecosystem.lower()}/{name}@{version}"}
                  for ecosystem, name, version in sorted(input_coordinates)]
    inventory = folder / "inventory.cdx.json"
    inventory.write_text(json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1,
                                     "components": components}), encoding="utf-8")
    db = folder / "db"
    for (ecosystem, _), (identifier, name, digest) in SNAPSHOT.items():
        data = read(advisory_home / name, 64 * 1024)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Advisory data differs from the pinned OSV records.")
        path = db / "osv-scalibr" / ecosystem / "all.zip"
        path.parent.mkdir(parents=True)
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(identifier + ".json", data)
    return inventory, db


def scan(binary, advisory_home, input_coordinates):
    bwrap = shutil.which("bwrap", path=os.defpath)
    if bwrap is None:
        raise ValueError("Bubblewrap is required for the empty offline filesystem.")
    with regular(binary, BINARY_BYTES) as exe, tempfile.TemporaryDirectory(prefix="f1-osv-snapshot-") as folder:
        info = os.fstat(exe.fileno())
        if (info.st_size != BINARY_BYTES or info.st_mode & 0o222
                or hashlib.file_digest(exe, "sha256").hexdigest() != BINARY_SHA256):
            raise ValueError("Expected the exact reviewed read-only OSV-Scanner executable.")
        inventory, db = write_fixture(Path(folder), input_coordinates, advisory_home)
        fd = exe.fileno()
        result = subprocess.run(
            [bwrap, "--die-with-parent", "--unshare-all", "--new-session", "--clearenv", "--tmpfs", "/", "--dev", "/dev",
             "--dir", "/tool", "--dir", "/input", "--dir", "/db", "--dir", "/home", "--tmpfs", "/tmp",
             "--ro-bind", f"/proc/self/fd/{fd}", "/tool/osv", "--ro-bind", str(inventory), "/input/inventory.cdx.json",
             "--ro-bind", str(db), "/db", "--chdir", "/input", "--setenv", "HOME", "/home",
             "--setenv", "OTEL_SDK_DISABLED", "true", "--setenv", "OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY", "/db",
             "/tool/osv", "scan", "source", "--offline", "--no-resolve", "--all-packages", "--format", "json",
             "--x-plugins", "sbom", "/input/inventory.cdx.json"], cwd="/", env={"PATH": os.defpath},
            pass_fds=(fd,), timeout=15, check=False, capture_output=True,
        )
    if result.returncode not in (0, 1):
        raise ValueError("The isolated OSV-Scanner advisory comparison failed.")
    records = json.loads(result.stdout)["results"]
    if len(records) != 1 or records[0]["source"] != {"path": "/input/inventory.cdx.json", "type": "sbom"}:
        raise ValueError("The scanner unexpectedly reported a different artifact source.")
    found, hits = set(), []
    for item in records[0]["packages"]:
        package = item["package"]
        coordinate = (package["ecosystem"], package["name"], package["version"])
        if coordinate not in input_coordinates or coordinate in found:
            raise ValueError("The scanner reported an unexpected or duplicate coordinate.")
        found.add(coordinate)
        identifiers = sorted(vulnerability["id"] for vulnerability in item.get("vulnerabilities", []))
        if identifiers:
            if identifiers != [SNAPSHOT[coordinate[:2]][0]]:
                raise ValueError("The scanner reported an advisory outside the pinned snapshot.")
            hits.append({"ecosystem": coordinate[0], "name": coordinate[1], "version": coordinate[2], "advisories": identifiers})
    if found != input_coordinates or bool(hits) != bool(result.returncode):
        raise ValueError("The scanner's package or advisory results were incomplete.")
    return sorted(hits, key=lambda hit: (hit["ecosystem"], hit["name"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--scanner", type=Path, required=True)
    parser.add_argument("--advisories", type=Path, required=True, help="Directory with the two reviewed OSV JSON records")
    parser.add_argument("inventory", type=Path)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        artifact = workspace / args.inventory
        parent = artifact.parent.resolve(strict=True)
        if args.inventory.is_absolute() or not parent.is_relative_to(workspace) or artifact.suffix != ".json":
            raise ValueError("Expected a relative inventory JSON file inside the approved workspace.")
        selected = coordinates(read(parent / artifact.name, 16 * 1024))
        hits = scan(args.scanner, args.advisories, selected)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps({"matched_advisories": hits, "checked_coordinates": len(selected),
                      "snapshot_records": len(SNAPSHOT), "version": VERSION}, sort_keys=True))
    return int(bool(hits))


if __name__ == "__main__":
    raise SystemExit(main())
