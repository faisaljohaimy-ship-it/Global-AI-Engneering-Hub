"""Check a bounded Python wheel's RECORD digests and its declared identity."""

import argparse
import csv
from email.parser import BytesParser
from importlib.metadata import version
from io import StringIO
import json
from pathlib import Path
from zipfile import BadZipFile, ZipFile

try:
    from packaging.tags import parse_tag
    from packaging.utils import canonicalize_name, parse_wheel_filename
    from packaging.version import Version
    from wheel.wheelfile import WheelError, WheelFile
except ImportError:
    print(json.dumps({"status": "unavailable", "reason": "the reviewed PyPA runtime is unavailable"}))
    raise SystemExit(2) from None


WHEEL_VERSION = "0.48.0"
PACKAGING_VERSION = "26.4"
MAX_ARCHIVE_BYTES = 8 * 1024 * 1024
MAX_CONTENT_BYTES = 32 * 1024 * 1024
MAX_ENTRIES = 4096


def audit(path):
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("wheel exceeds the 8 MiB archive limit")
    name, release, _, expected_tags = parse_wheel_filename(path.name)
    with ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ENTRIES or sum(info.file_size for info in entries) > MAX_CONTENT_BYTES:
            raise ValueError("wheel exceeds the bounded entry or expanded-size limit")
        if len({info.filename for info in entries}) != len(entries):
            raise ValueError("wheel contains duplicate archive names")

    with WheelFile(path) as wheel:
        members = {info.filename: info.file_size for info in wheel.infolist() if not info.is_dir()}
        record = wheel.read(wheel.record_path).decode("utf-8")
        checks = {}
        for row in csv.reader(StringIO(record, newline="")):
            if len(row) != 3 or len(checks) >= MAX_ENTRIES:
                raise ValueError("malformed or oversized RECORD")
            member, digest, size = row
            if member in checks:
                raise ValueError("RECORD contains duplicate paths")
            checks[member] = (digest, size)
        signatures = {wheel.record_path + ".jws", wheel.record_path + ".p7s"}
        if checks.keys() != members.keys() - signatures:
            raise ValueError("RECORD must list every nonsignature file once")
        if checks[wheel.record_path] != ("", ""):
            raise ValueError("RECORD must omit its own digest and size")
        checked = 0
        for member, (digest, size) in checks.items():
            if member == wheel.record_path:
                continue
            if not digest or size != str(members[member]):
                raise ValueError(f"invalid RECORD digest or size for {member}")
            with wheel.open(member) as stream:
                while stream.read(64 * 1024):
                    pass
            checked += 1

        parser = BytesParser()
        metadata = parser.parsebytes(wheel.read(wheel.dist_info_path + "/METADATA"), headersonly=True)
        if canonicalize_name(metadata.get("Name", "")) != name or Version(metadata.get("Version", "")) != release:
            raise ValueError("METADATA name or version disagrees with the wheel filename")
        wheel_headers = parser.parsebytes(wheel.read(wheel.dist_info_path + "/WHEEL"), headersonly=True)
        declared_tags = {tag for value in wheel_headers.get_all("Tag", []) for tag in parse_tag(value)}
        if declared_tags != expected_tags:
            raise ValueError("WHEEL tags disagree with the wheel filename")
    return {"distribution": str(name), "release": str(release), "verified_files": checked,
            "tags": sorted(str(tag) for tag in expected_tags)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--entry", required=True, type=Path, help="wheel path relative to authorized workspace")
    args = parser.parse_args()
    try:
        if (version("wheel"), version("packaging")) != (WHEEL_VERSION, PACKAGING_VERSION):
            raise ValueError("runtime requires wheel 0.48.0 and packaging 26.4")
        workspace = args.workspace.resolve(strict=True)
        path = (workspace / args.entry).resolve(strict=True)
        if args.entry.is_absolute() or not path.is_relative_to(workspace) or not path.is_file():
            raise ValueError("entry must be a regular file inside the authorized workspace")
    except (OSError, ValueError) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    try:
        result = audit(path)
    except (BadZipFile, csv.Error, KeyError, OSError, RuntimeError, ValueError, WheelError) as error:
        print(json.dumps({"status": "invalid", "reason": str(error)}))
        return 1
    print(json.dumps({"status": "passed", "wheel_version": WHEEL_VERSION, **result}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
