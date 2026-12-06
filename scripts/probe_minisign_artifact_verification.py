"""Exercise offline signature verification with disposable synthetic keys and one artifact."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/minisign-artifact-verifier/check.py"
DATA = b"synthetic build revision: fixture-1\n"


def pinned_binary(path):
    spec = importlib.util.spec_from_file_location("minisign_verifier", TOOL)
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    with verifier.open_regular(path, 288_200) as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != verifier.BINARY_SHA256:
            raise SystemExit("The fixture requires the reviewed Minisign executable.")
    return path.resolve(strict=True)


def tool(binary, private, *arguments):
    subprocess.run([str(binary), *map(str, arguments)], cwd=private,
                   env={"HOME": str(private), "LANG": "C.UTF-8"},
                   capture_output=True, check=True, timeout=10)


def verify(workspace, binary, public="trusted.pub", artifact="artifact"):
    process = subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), "--minisign", str(binary),
         "--public-key", public, "--signature", "artifact.minisig", artifact],
        capture_output=True, check=False, timeout=15, text=True,
    )
    return process.returncode, json.loads(process.stdout) if process.stdout else process.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    binary = pinned_binary(args.binary)
    with tempfile.TemporaryDirectory(prefix="f1-minisign-proof-") as directory:
        root = Path(directory)
        workspace, private = root / "inputs", root / "private"
        workspace.mkdir(mode=0o700)
        private.mkdir(mode=0o700)
        artifact, signature = workspace / "artifact", workspace / "artifact.minisig"
        artifact.write_bytes(DATA)
        signing_key = private / "synthetic.key"
        tool(binary, private, "-G", "-W", "-p", workspace / "trusted.pub", "-s", signing_key)
        tool(binary, private, "-G", "-W", "-p", workspace / "different.pub", "-s", private / "different.key")
        tool(binary, private, "-S", "-s", signing_key, "-m", artifact, "-x", signature, "-t", "fixture-1")
        signing_key.unlink()
        (private / "different.key").unlink()

        good, accepted = verify(workspace, binary)
        if good != 0 or not accepted["verified"] or accepted["artifact_sha256"] != hashlib.sha256(DATA).hexdigest():
            raise SystemExit(f"The valid archive fixture did not verify: {accepted}")
        wrong_key, wrong = verify(workspace, binary, "different.pub")
        if wrong_key != 1 or wrong["verified"] or wrong["public_key_sha256"] == accepted["public_key_sha256"]:
            raise SystemExit(f"An unrelated public key was accepted: {wrong}")
        artifact.write_bytes(DATA + b"changed\n")
        tamper, invalid = verify(workspace, binary)
        if tamper != 1 or invalid["verified"]:
            raise SystemExit(f"A tampered artifact was accepted: {invalid}")
        artifact.write_bytes(DATA)
        signature.write_bytes(signature.read_bytes().replace(b"trusted comment: fixture-1", b"trusted comment: fixture-2"))
        altered_comment, mismatch = verify(workspace, binary)
        if altered_comment != 1 or mismatch["verified"]:
            raise SystemExit(f"An altered signed comment was accepted: {mismatch}")
        scope, failure = verify(workspace, binary, artifact="../outside")
        if scope != 2 or "approved workspace" not in failure or list(private.iterdir()):
            raise SystemExit(f"Scope or ephemeral key cleanup failed: {failure}")
        print(json.dumps({"status": "passed", "version": accepted["version"], "valid_signature": good,
                          "artifact_sha256": accepted["artifact_sha256"], "tampered_artifact": tamper,
                          "wrong_public_key": wrong_key, "changed_trusted_comment": altered_comment,
                          "outside_workspace": scope, "generated_private_keys_retained": 0}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
