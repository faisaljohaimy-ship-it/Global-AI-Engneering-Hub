"""Verify a bounded artifact and detached Minisign signature with a supplied public key."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile


VERSION = "0.12"
BINARY_SHA256 = "2c74dffcc1c9a5ee55957c60971998ace2b89f22585631594ec2152c588af8db"
MAX_ARTIFACT = 16 * 1024 * 1024


def open_regular(path, limit):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    stream = os.fdopen(os.open(path, flags), "rb")
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        stream.close()
        raise ValueError("Expected a regular input file within its byte limit.")
    return stream


def snapshot(workspace, path, limit):
    candidate = workspace / path
    parent = candidate.parent.resolve(strict=True)
    if path.is_absolute() or not parent.is_relative_to(workspace):
        raise ValueError("Expected each input to be relative to the approved workspace.")
    with open_regular(parent / candidate.name, limit) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The input exceeded its byte limit while reading it.")
    return data


def public_key_bytes(document):
    lines = document.splitlines()
    if len(lines) != 2 or not lines[0].startswith(b"untrusted comment: "):
        raise ValueError("Expected a two-line Minisign public key file.")
    key = base64.b64decode(lines[1], validate=True)
    if len(key) != 42 or key[:2] != b"Ed":
        raise ValueError("Expected an Ed25519 Minisign public key.")
    return key


def verification(binary, artifact, signature, public_key):
    with open_regular(binary, 288_200) as executable:
        if hashlib.file_digest(executable, "sha256").hexdigest() != BINARY_SHA256:
            raise ValueError("The executable does not match the reviewed Minisign 0.12 binary.")
        with tempfile.TemporaryDirectory(prefix="f1-minisign-verification-") as folder:
            workspace = Path(folder)
            (workspace / "artifact").write_bytes(artifact)
            (workspace / "artifact.minisig").write_bytes(signature)
            (workspace / "trusted.pub").write_bytes(public_key)
            descriptor = executable.fileno()
            result = subprocess.run(
                [f"/proc/self/fd/{descriptor}", "-V", "-H", "-q", "-m", "artifact",
                 "-x", "artifact.minisig", "-p", "trusted.pub"],
                cwd=workspace, env={"HOME": folder, "LANG": "C.UTF-8"}, pass_fds=(descriptor,),
                capture_output=True, check=False, timeout=10,
            )
    if result.returncode not in (0, 1):
        raise ValueError("Minisign verification did not complete.")
    return result.returncode == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--minisign", type=Path, required=True, help="Reviewed Linux x86-64 Minisign executable")
    parser.add_argument("--public-key", type=Path, required=True, help="Independently trusted Minisign .pub file")
    parser.add_argument("--signature", type=Path, required=True, help="Detached Minisign signature")
    parser.add_argument("artifact", type=Path)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        artifact = snapshot(workspace, args.artifact, MAX_ARTIFACT)
        signature = snapshot(workspace, args.signature, 4096)
        public_key = snapshot(workspace, args.public_key, 1024)
        key_fingerprint = hashlib.sha256(public_key_bytes(public_key)).hexdigest()
        verified = verification(args.minisign, artifact, signature, public_key)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps({"verified": verified, "version": VERSION, "bytes": len(artifact),
                      "artifact_sha256": hashlib.sha256(artifact).hexdigest(),
                      "signature_sha256": hashlib.sha256(signature).hexdigest(),
                      "public_key_sha256": key_fingerprint}, sort_keys=True))
    return 0 if verified else 1


if __name__ == "__main__":
    raise SystemExit(main())
