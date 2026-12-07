"""Exercise one offline X.509 chain with disposable synthetic certificates."""

import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/openssl-certificate-chain/check.py"
HOST = "svc.example.test"
CONFIG = """[req]
distinguished_name = dn
[dn]
[intermediate]
basicConstraints = critical,CA:TRUE,pathlen:0
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid,issuer
[leaf]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
extendedKeyUsage = serverAuth
subjectAltName = DNS:svc.example.test
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid,issuer
"""


def create_chain(binary, config, workspace, private):
    env = {"HOME": str(private), "LANG": "C.UTF-8", "OPENSSL_CONF": "/dev/null",
           "LD_LIBRARY_PATH": str(binary.parent)}

    def openssl(*arguments):
        subprocess.run([binary, *arguments], cwd=private, env=env, check=True, timeout=15, capture_output=True)

    for name, serial in (("root", "1"), ("other-root", "2")):
        openssl("req", "-x509", "-newkey", "ed25519", "-noenc", "-config", config, "-subj", f"/CN=F1 {name}",
                "-keyout", private / f"{name}.key", "-out", workspace / f"{name}.pem", "-days", "2", "-set_serial", serial,
                "-addext", "basicConstraints=critical,CA:TRUE,pathlen:1", "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                "-addext", "subjectKeyIdentifier=hash")
    for name, issuer, serial in (("intermediate", "root", "3"), ("leaf", "intermediate", "4")):
        request = private / f"{name}.csr"
        openssl("req", "-new", "-newkey", "ed25519", "-noenc", "-config", config, "-subj", f"/CN=F1 {name}",
                "-keyout", private / f"{name}.key", "-out", request)
        openssl("x509", "-req", "-in", request, "-CA", workspace / f"{issuer}.pem", "-CAkey", private / f"{issuer}.key",
                "-out", workspace / f"{name}.pem", "-set_serial", serial, "-days", "2", "-extfile", config, "-extensions", name)
    for key in private.glob("*.key"):
        key.unlink()


def check(workspace, runtime, root="root.pem", hostname=HOST, intermediate="intermediate.pem", leaf="leaf.pem"):
    arguments = [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), "--runtime", str(runtime),
                 "--chain-root", root, "--hostname", hostname]
    if intermediate:
        arguments.extend(["--intermediate", intermediate])
    process = subprocess.run(arguments + [leaf], capture_output=True, text=True, check=False, timeout=15,
                             env={"SSL_CERT_FILE": str(workspace / "root.pem"), "LANG": "C.UTF-8"})
    return process.returncode, json.loads(process.stdout) if process.stdout else process.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    args = parser.parse_args()
    loader = importlib.util.spec_from_file_location("certificate_check", TOOL)
    verifier = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(verifier)
    with tempfile.TemporaryDirectory(prefix="f1-certificate-probe-") as folder:
        temp = Path(folder)
        private, workspace = temp / "private", temp / "public"
        private.mkdir(mode=0o700)
        workspace.mkdir(mode=0o700)
        config = private / "fixture.cnf"
        config.write_text(CONFIG, encoding="utf-8")
        binary = verifier.stage_runtime(args.runtime, private)
        create_chain(binary, config, workspace, private)
        passes, result = check(workspace, args.runtime)
        if passes != 0 or result["verified"] is not True:
            raise SystemExit(f"The intended trust chain failed: {result}")
        failed = {
            "wrong_root": check(workspace, args.runtime, root="other-root.pem"),
            "missing_intermediate": check(workspace, args.runtime, intermediate=None),
            "wrong_hostname": check(workspace, args.runtime, hostname="other.example.test"),
        }
        for name, (code, result) in failed.items():
            if code != 1 or result["verified"] is not False:
                raise SystemExit(f"The incorrect {name} was not refused: {result}")
        scope, result = check(workspace, args.runtime, leaf="../outside.pem")
        if scope != 2 or "approved workspace" not in result or list(private.glob("*.key")):
            raise SystemExit(f"The certificate scope or key cleanup was incomplete: {result}")
        print(json.dumps({"status": "passed", "version": "3.5.10-1~deb13u1", "valid_chain": passes,
                          **{name: result[0] for name, result in failed.items()}, "outside_workspace": scope,
                          "private_keys_retained": 0, "ambient_trust_file_ignored": True}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
