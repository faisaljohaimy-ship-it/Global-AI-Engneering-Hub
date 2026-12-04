"""Verify a bounded single Zstandard frame and the SHA-256 of its decoded bytes."""

import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import stat


VERSION = 10600
LIBRARY_SHA256 = "2d490a5f7cef99f1af97ca19df604b3d3cae5433b56d4bf18836fdd3032ad8ef"
MAX_INPUT = 8 * 1024 * 1024
MAX_OUTPUT = 16 * 1024 * 1024
FRAME_MAGIC = b"\x28\xb5\x2f\xfd"


def bounded_input(path, limit):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    stream = os.fdopen(os.open(path, flags), "rb")
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        stream.close()
        raise ValueError("Expected a regular file inside the byte limit.")
    return stream


def bind(library, name, result_type, *argument_types):
    function = getattr(library, name)
    function.argtypes = argument_types
    function.restype = result_type
    return function


def load_library(path):
    with bounded_input(path, 2 * 1024 * 1024) as binary:
        if hashlib.file_digest(binary, "sha256").hexdigest() != LIBRARY_SHA256:
            raise ValueError("The Zstandard library does not match the reviewed build.")
        library = ctypes.CDLL(f"/proc/self/fd/{binary.fileno()}")
    if bind(library, "ZSTD_versionNumber", ctypes.c_uint)() != VERSION:
        raise ValueError("Expected Zstandard 1.6.0.")
    return library


def decode(library, data, limit):
    if not data.startswith(FRAME_MAGIC):
        raise ValueError("Expected one standard Zstandard frame.")
    size_t, pointer = ctypes.c_size_t, ctypes.c_void_p
    source = ctypes.c_char_p
    frame_size = bind(library, "ZSTD_findFrameCompressedSize", size_t, source, size_t)
    content_size = bind(library, "ZSTD_getFrameContentSize", ctypes.c_ulonglong, source, size_t)
    is_error = bind(library, "ZSTD_isError", ctypes.c_uint, size_t)
    decompress = bind(library, "ZSTD_decompress", size_t, pointer, size_t, source, size_t)
    frame_bytes = frame_size(data, len(data))
    if is_error(frame_bytes) or frame_bytes != len(data):
        raise ValueError("Frame is truncated or contains trailing bytes.")
    expected_size = content_size(data, len(data))
    if expected_size >= (1 << 64) - 2:
        raise ValueError("Frame must declare its decoded content size.")
    if expected_size > limit:
        raise ValueError("Frame exceeds the decoded byte limit.")
    output = ctypes.create_string_buffer(max(1, expected_size))
    actual_size = decompress(output, expected_size, data, len(data))
    if is_error(actual_size) or actual_size != expected_size:
        raise ValueError("Frame could not be decoded to its declared size.")
    return actual_size, hashlib.sha256(memoryview(output)[:actual_size]).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--library", required=True, type=Path, help="Reviewed Linux x86-64 libzstd.so.1.6.0")
    parser.add_argument("--sha256", required=True, help="Expected SHA-256 of the decoded bytes")
    parser.add_argument("--max-bytes", required=True, type=int, help="Operator-approved decoded byte cap")
    parser.add_argument("frame", type=Path, help="One .zst file relative to the approved workspace")
    args = parser.parse_args()
    try:
        if not 0 <= args.max_bytes <= MAX_OUTPUT or not re.fullmatch(r"[a-f0-9]{64}", args.sha256):
            raise ValueError("Supply a SHA-256 digest and a decoded-byte limit from 0 to 16777216.")
        workspace = args.workspace.resolve(strict=True)
        frame = workspace / args.frame
        parent = frame.parent.resolve(strict=True)
        if args.frame.is_absolute() or frame.suffix != ".zst" or not parent.is_relative_to(workspace):
            raise ValueError("Expected a .zst file within the approved workspace.")
        with bounded_input(parent / frame.name, MAX_INPUT) as stream:
            data = stream.read(MAX_INPUT + 1)
        if len(data) > MAX_INPUT:
            raise ValueError("Frame grew beyond the input byte limit.")
        library = load_library(args.library)
    except (OSError, AttributeError, ValueError) as error:
        parser.error(str(error))
    try:
        size, observed = decode(library, data, args.max_bytes)
    except ValueError as error:
        print(json.dumps({"matched": False, "reason": str(error), "version": "1.6.0"}, sort_keys=True))
        return 1
    matched = observed == args.sha256
    print(json.dumps({"matched": matched, "decoded_bytes": size, "sha256": observed, "version": "1.6.0"}, sort_keys=True))
    return 0 if matched else 1


if __name__ == "__main__":
    raise SystemExit(main())
