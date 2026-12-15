#!/usr/bin/env python3
"""Build a deterministic, public-safe F1 0.2.3 operations ZIP with no network use.

Only PACKAGING_FILES.txt entries are packaged. Raw state, host evidence, caches
and temporary files are never discovered into an artifact. Fixed timestamps,
permissions and uncompressed ZIP entries make identical inputs byte-identical
without relying on a particular zlib version.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import zipfile

KIT = Path(__file__).resolve().parents[1]
NAME = "F1_Always_On_0.2.3"
PIN = "c3055ab0234bc19c8510acffc8cf71811538ecfc"
FILE_LIST = "PACKAGING_FILES.txt"
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
ROOT_FILES = {FILE_LIST, "README_AR.md", "README_EN.md", "dashboard.html"}
REFERENCE_FILES = {"README.md", "UPSTREAM_LICENSE.txt", "runtime-pins.json", "f1-runtime.service"}


def permitted(relative: str) -> bool:
    path = PurePosixPath(relative)
    if path.is_absolute() or str(path) != relative or "\\" in relative or len(path.parts) not in (1, 2):
        return False
    if any(part in (".", "..") or part.startswith(".") or not re.fullmatch(r"[A-Za-z0-9_.-]+", part)
           for part in path.parts):
        return False
    if len(path.parts) == 1:
        return relative in ROOT_FILES
    directory, name = path.parts
    if directory == "tools":
        return path.suffix in (".py", ".sh")
    if directory == "tests":
        return name.startswith("test_") and path.suffix == ".py"
    if directory == "systemd":
        return path.suffix in (".service", ".timer")
    if directory == "reference":
        return name in REFERENCE_FILES
    if directory == "docs":
        return path.suffix in (".md", ".csv", ".json")
    if directory == "prompts":
        return path.suffix == ".md"
    return relative == "evidence/LOCAL_VALIDATION.json"


def read_regular(root: Path, relative: str) -> bytes:
    path = root / relative
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError("symlink source path refused: " + relative)
        if part == root:
            break
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("source must be a single-link regular file: " + relative)
    if info.st_size > 2 * 1024 * 1024:
        raise ValueError("source file exceeds the 2 MiB packaging limit: " + relative)
    return path.read_bytes()


def payloads(root: Path) -> dict[str, bytes]:
    root = root.absolute()
    if root.is_symlink() or not root.is_dir():
        raise ValueError("package root must be a real directory")
    listing = read_regular(root, FILE_LIST)
    names = [line for line in listing.decode("utf-8").splitlines() if line and not line.startswith("#")]
    if FILE_LIST not in names or len(names) != len(set(names)):
        raise ValueError("packaging list must include itself and contain no duplicates")
    if not names or any(not permitted(name) for name in names):
        raise ValueError("unsafe or unsupported packaging-list entry")
    result = {name: read_regular(root, name) for name in sorted(names)}
    if sum(map(len, result.values())) > 20 * 1024 * 1024:
        raise ValueError("source package exceeds the 20 MiB limit")
    pins = json.loads(result["reference/runtime-pins.json"])
    if pins.get("version") != "0.2.3" or pins.get("commit") != PIN:
        raise ValueError("runtime pin changed; this builder is for the reviewed 0.2.3 kit")
    return result


def publication_metadata(kind: str, source_sha: str | None, pr_head: str | None) -> dict:
    if kind not in ("local", "candidate", "main"):
        raise ValueError("publication must be local, candidate or main")
    for value in (source_sha, pr_head):
        if value is not None and not COMMIT.fullmatch(value):
            raise ValueError("commit metadata must be a complete lowercase 40-character Git SHA")
    if kind != "local" and source_sha is None:
        raise ValueError("candidate/main publication requires --source-sha")
    if kind == "candidate" and pr_head is None:
        raise ValueError("candidate publication requires the real --pr-head separately from the checkout SHA")
    if kind != "candidate" and pr_head is not None:
        raise ValueError("--pr-head applies only to candidate publication")
    return {"format": "f1-operations-kit-publication-v1", "kit_version": "1.0.0",
            "runtime": {"version": "0.2.3", "commit": PIN},
            "publication": {"kind": kind, "checkout_commit": source_sha,
                            "pull_request_head": pr_head,
                            "metadata_authority": "declared by the builder caller; CI must verify the actual checkout",
                            "main_means": "main branch artifact; it does not certify other parallel workflow or release gates"},
            "release_acceptance": "NOT_EVALUATED", "external_host_acceptance": "NOT_EVALUATED",
            "determinism": "sorted allowlist, fixed ZIP metadata, ZIP_STORED, no build timestamp or host path"}


def as_json(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def assemble(root: Path, *, kind: str = "local", source_sha: str | None = None,
             pr_head: str | None = None) -> tuple[bytes, bytes, bytes]:
    metadata = as_json(publication_metadata(kind, source_sha, pr_head))
    files = payloads(root)
    files["PUBLICATION.json"] = metadata
    manifest = "".join(hashlib.sha256(data).hexdigest() + "  " + name + "\n"
                       for name, data in sorted(files.items())).encode("utf-8")
    files["MANIFEST.sha256"] = manifest
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(NAME + "/" + name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.compress_type = zipfile.ZIP_STORED
            mode = 0o755 if name.startswith("tools/") and name.endswith((".py", ".sh")) else 0o644
            info.external_attr = (stat.S_IFREG | mode) << 16
            archive.writestr(info, data)
    return output.getvalue(), manifest, metadata


def write_build(root: Path, output_dir: Path, *, kind: str = "local",
                source_sha: str | None = None, pr_head: str | None = None) -> dict:
    root, output_dir = root.absolute(), output_dir.absolute()
    if output_dir == root or root in output_dir.parents:
        raise ValueError("build output must be outside the source package")
    for parent in (output_dir, *output_dir.parents):
        if parent.is_symlink():
            raise ValueError("symlink output path refused")
    if output_dir.exists():
        raise ValueError("output directory already exists; use a new artifact directory")
    if not output_dir.parent.is_dir():
        raise ValueError("output parent directory must already exist")
    archive, manifest, metadata = assemble(root, kind=kind, source_sha=source_sha, pr_head=pr_head)
    zip_name = NAME + ".zip"
    digest = hashlib.sha256(archive).hexdigest()
    artifacts = {zip_name: archive, zip_name + ".sha256": (digest + "  " + zip_name + "\n").encode(),
                 "MANIFEST.sha256": manifest, "PUBLICATION.json": metadata}
    output_dir.mkdir(mode=0o700)
    for name, data in artifacts.items():
        descriptor = os.open(output_dir / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    return {"artifacts": [str(output_dir / name) for name in sorted(artifacts)],
            "zip_sha256": digest, "publication_kind": kind,
            "runtime_commit": PIN, "release_acceptance": "NOT_EVALUATED"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True, help="new directory outside the source kit")
    parser.add_argument("--source-sha", help="actual publication/workflow checkout commit, not the runtime pin")
    parser.add_argument("--publication", choices=("local", "candidate", "main"), default="local")
    parser.add_argument("--pr-head", help="real PR head; required for candidate, separate from a synthetic merge SHA")
    args = parser.parse_args(argv)
    try:
        result = write_build(KIT, args.output_dir, kind=args.publication,
                             source_sha=args.source_sha, pr_head=args.pr_head)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, UnicodeError) as error:
        print("BUILD REFUSED: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
