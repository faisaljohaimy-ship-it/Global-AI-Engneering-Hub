"""Validate one leaf certificate against explicitly supplied public CA certificates, offline."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


VERSION = "3.5.10-1~deb13u1"
CERT = re.compile(rb"-----BEGIN CERTIFICATE-----\r?\n[A-Za-z0-9+/=\r\n]+\r?\n-----END CERTIFICATE-----")
HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
RUNTIME = {
    "openssl": (1_103_272, "f2c0a1d66c49d2c4ba6988afaa4e44a3218846152c9f2fdfe9e7680e19854a76"),
    "libssl.so.3": (1_109_952, "3a1d053113aa86882196c6d649222261e2e12cb5bc279a434952124cc4fcff20"),
    "libcrypto.so.3": (6_529_600, "95b6c56e628dbd98abd9b4a3c1b1e9784352d9209a05d29eb31e11aeb20178ab"),
}


def read_regular(path, limit):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("Expected a regular input file within its byte limit.")
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The input exceeded its byte limit while reading it.")
    return data


def certificate(workspace, relative):
    path = workspace / relative
    parent = path.parent.resolve(strict=True)
    if relative.is_absolute() or not parent.is_relative_to(workspace):
        raise ValueError("Expected a relative certificate path within the approved workspace.")
    data = read_regular(parent / path.name, 64 * 1024)
    if not CERT.fullmatch(data.strip()):
        raise ValueError("Each input must contain exactly one public PEM certificate.")
    return data


def stage_runtime(runtime, workspace):
    for name, (size, digest) in RUNTIME.items():
        data = read_regular(runtime / name, size)
        if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("OpenSSL must match the reviewed Debian executable and libraries.")
        (workspace / name).write_bytes(data)
    binary = workspace / "openssl"
    binary.chmod(0o500)
    return binary


def verify(runtime, hostname, leaf, root_ca, intermediate):
    with tempfile.TemporaryDirectory(prefix="f1-certificate-chain-") as folder:
        workspace = Path(folder)
        binary = stage_runtime(runtime, workspace)
        (workspace / "leaf.pem").write_bytes(leaf)
        (workspace / "root.pem").write_bytes(root_ca)
        arguments = [binary, "verify", "-no-CAfile", "-no-CApath", "-no-CAstore", "-trusted", "root.pem",
                     "-purpose", "sslserver", "-verify_hostname", hostname]
        if intermediate is not None:
            (workspace / "intermediate.pem").write_bytes(intermediate)
            arguments.extend(["-untrusted", "intermediate.pem"])
        result = subprocess.run(
            arguments + ["leaf.pem"], cwd=workspace, capture_output=True, text=True, timeout=10, check=False,
            env={"HOME": folder, "LANG": "C.UTF-8", "OPENSSL_CONF": "/dev/null", "LD_LIBRARY_PATH": folder},
        )
    if result.returncode == 0 and result.stdout.strip() == "leaf.pem: OK":
        return True
    if result.returncode == 2 and "verification failed" in result.stderr:
        return False
    raise ValueError("OpenSSL could not complete certificate verification.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True, help="Reviewed Debian amd64 runtime directory")
    parser.add_argument("--hostname", required=True, help="Expected DNS hostname in the leaf certificate")
    parser.add_argument("--chain-root", type=Path, required=True, help="Operator-trusted public root certificate")
    parser.add_argument("--intermediate", type=Path, help="Untrusted public intermediate certificate")
    parser.add_argument("leaf", type=Path)
    args = parser.parse_args()
    try:
        if len(args.hostname) > 253 or not all(HOST_LABEL.fullmatch(label) for label in args.hostname.split(".")):
            raise ValueError("Expected a bounded DNS hostname.")
        workspace = args.workspace.resolve(strict=True)
        leaf = certificate(workspace, args.leaf)
        root_ca = certificate(workspace, args.chain_root)
        intermediate = certificate(workspace, args.intermediate) if args.intermediate else None
        passed = verify(args.runtime, args.hostname, leaf, root_ca, intermediate)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps({"verified": passed, "version": VERSION, "hostname": args.hostname,
                      "trust_anchor_sha256": hashlib.sha256(root_ca).hexdigest()}, sort_keys=True))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
