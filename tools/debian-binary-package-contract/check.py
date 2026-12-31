"""Read bounded Debian binary package control metadata without installation or extraction."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tarfile
import tempfile
import zlib


VERSION = "1.22.22"
MAX_PACKAGE = 4 * 1024 * 1024
MAX_CONTROL_TAR = 256 * 1024
RUNTIME = {
    "dpkg-deb": (182_816, "5346e5fdfdc81d58bbc9d2a3de20ff3738dc479cdb04cc52b91503cbb13440eb"),
    "libbz2.so.1.0": (74_688, "c630f057efedc12f848710d71f40283895591e5b4608539f387895c64e0553da"),
    "libmd.so.0": (59_472, "1c8c51474c0eb67dabd9f1605097eb58195cdabef64427ae17cfcd2053c37479"),
    "libzstd.so.1": (825_336, "2b6086dc619ad12d716a5a6a6cec162b7ff9a71bd772b1d07b51751c503afefd"),
    "libz.so.1": (125_376, "6c13931760210e8b391b63a337dfe4071346c4ad6e3827694edb7b6989bb16dd"),
    "liblzma.so.5": (198_832, "7ca392e92ebb94b6f8ee094cbd5243185e4452377b94acc657f7ba8c8f9dda2c"),
}
FIELD_PATTERNS = {
    "Package": re.compile(r"[a-z0-9][a-z0-9+.\-]{1,127}"),
    "Version": re.compile(r"[0-9][0-9A-Za-z.+:~\-]{0,127}"),
    "Architecture": re.compile(r"[a-z0-9][a-z0-9\-]{0,31}"),
}
CANONICAL_FIELDS = {key.lower(): key for key in FIELD_PATTERNS}


def read_file(path, maximum):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > maximum:
            raise ValueError("Expected a regular file within its byte limit.")
        data = stream.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("File grew beyond its byte limit.")
    return data


def control_bytes(package):
    if not package.startswith(b"!<arch>\n"):
        raise ValueError("Expected a standard Debian binary package archive.")
    offset = 8
    members = []
    for _ in range(3):
        header = package[offset:offset + 60]
        if len(header) != 60 or header[58:] != b"`\n" or not header[48:58].strip().isdigit():
            raise ValueError("Invalid Debian binary package member header.")
        name = header[:16].rstrip().removesuffix(b"/")
        size = int(header[48:58])
        start, end = offset + 60, offset + 60 + size
        offset = end + size % 2
        if offset > len(package) or (size % 2 and package[end:offset] != b"\n"):
            raise ValueError("Invalid Debian binary package member size.")
        members.append((name, package[start:end]))
    if (offset != len(package) or members[0] != (b"debian-binary", b"2.0\n")
            or members[1][0] not in {b"control.tar", b"control.tar.gz"}
            or members[2][0] not in {b"data.tar", b"data.tar.gz", b"data.tar.xz", b"data.tar.zst"}):
        raise ValueError("Expected three standard Debian members and a plain or gzip control archive.")
    name, control = members[1]
    if name == b"control.tar.gz":
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        control = decoder.decompress(control, MAX_CONTROL_TAR + 1)
        if not decoder.eof or decoder.unused_data:
            raise ValueError("Control gzip is incomplete, noncanonical, or exceeds its decoded limit.")
    if not control or len(control) > MAX_CONTROL_TAR:
        raise ValueError("Control archive exceeded its byte limit.")
    return control


def metadata(control_tar):
    with tarfile.open(fileobj=io.BytesIO(control_tar), mode="r:") as archive:
        controls = [item for item in archive if item.name in ("control", "./control")]
        if len(controls) != 1 or not controls[0].isfile() or controls[0].size > 16 * 1024:
            raise ValueError("Expected one small regular control record.")
        with archive.extractfile(controls[0]) as source:
            control = source.read().decode("utf-8")
    if "\r" in control:
        if re.search(r"\r(?!\n)|(?<!\r)\n", control):
            raise ValueError("Control line endings must be consistently LF or CRLF.")
        control = control.replace("\r\n", "\n")
    found = {}
    seen = set()
    paragraph_ended = False
    previous_field = None
    for row in control.split("\n"):
        if not row.strip(" \t"):
            paragraph_ended = bool(seen)
            continue
        if paragraph_ended:
            raise ValueError("Expected exactly one control paragraph.")
        if row.startswith((" ", "\t")):
            if not seen:
                raise ValueError("Control continuation requires a preceding field.")
            if previous_field is not None:
                raise ValueError("Package, Version, and Architecture must be single-line fields.")
            continue
        key, delimiter, value = row.partition(":")
        if not delimiter or key.startswith(("#", "-")) or not re.fullmatch(r"[!-9;-~]+", key):
            raise ValueError("Expected a valid binary control field.")
        normalized = key.lower()
        if normalized in seen:
            raise ValueError("Repeated binary control field.")
        seen.add(normalized)
        previous_field = CANONICAL_FIELDS.get(normalized)
        if previous_field is not None:
            value = value.strip(" \t")
            if not FIELD_PATTERNS[previous_field].fullmatch(value):
                raise ValueError("Invalid metadata field.")
            found[previous_field] = value
    if found.keys() != FIELD_PATTERNS.keys():
        raise ValueError("Package, Version, and Architecture are required.")
    return found


def read_metadata(runtime, package):
    expected_control = control_bytes(package)
    with tempfile.TemporaryDirectory(prefix="f1-deb-metadata-") as folder:
        private = Path(folder)
        for name, (size, digest) in RUNTIME.items():
            data = read_file(runtime / name, size)
            if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("The dpkg binary or a library differs from the reviewed Debian runtime.")
            (private / name).write_bytes(data)
        binary = private / "dpkg-deb"
        binary.chmod(0o500)
        (private / "artifact.deb").write_bytes(package)
        result = subprocess.run([binary, "--ctrl-tarfile", "artifact.deb"], cwd=private,
                                env={"HOME": folder, "LANG": "C.UTF-8", "LD_LIBRARY_PATH": folder},
                                timeout=10, capture_output=True, check=False)
    if result.returncode != 0 or result.stdout != expected_control:
        raise ValueError("dpkg did not read the validated control stream.")
    return metadata(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--package", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--architecture", required=True)
    parser.add_argument("artifact", type=Path)
    args = parser.parse_args()
    expected = {"Package": args.package, "Version": args.version, "Architecture": args.architecture}
    try:
        workspace = args.workspace.resolve(strict=True)
        artifact = workspace / args.artifact
        parent = artifact.parent.resolve(strict=True)
        if args.artifact.is_absolute() or not parent.is_relative_to(workspace) or artifact.suffix != ".deb":
            raise ValueError("Expected a relative .deb file within the approved workspace.")
        if any(not FIELD_PATTERNS[key].fullmatch(value) for key, value in expected.items()):
            raise ValueError("Expected normalized Debian binary package metadata.")
        observed = read_metadata(args.runtime, read_file(parent / artifact.name, MAX_PACKAGE))
    except (OSError, ValueError, subprocess.TimeoutExpired, tarfile.TarError, zlib.error) as error:
        parser.error(str(error))
    matched = observed == expected
    print(json.dumps({"matched": matched, "observed": observed, "expected": expected, "dpkg_version": VERSION}, sort_keys=True))
    return 0 if matched else 1


if __name__ == "__main__":
    raise SystemExit(main())
