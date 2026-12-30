"""Check two synthetic package ecosystems through the isolated Syft conversion."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/syft-spdx-provenance/check.py"
NAMESPACE = "https://example.invalid/f1/spdx/fixture-1"


def document():
    packages = []
    for index, (ecosystem, name, version) in enumerate((("pypi", "fixture-widget", "1.2.3"), ("npm", "fixture-helper", "2.0.0"))):
        packages.append({"name": name, "versionInfo": version, "SPDXID": f"SPDXRef-Package-{index}",
                         "downloadLocation": "NOASSERTION", "filesAnalyzed": False, "licenseConcluded": "NOASSERTION",
                         "licenseDeclared": "NOASSERTION", "copyrightText": "NOASSERTION",
                         "externalRefs": [{"referenceCategory": "PACKAGE-MANAGER", "referenceType": "purl",
                                           "referenceLocator": f"pkg:{ecosystem}/{name}@{version}"}]})
    return {"spdxVersion": "SPDX-2.3", "dataLicense": "CC0-1.0", "SPDXID": "SPDXRef-DOCUMENT",
            "name": "fixture-package-inventory", "documentNamespace": NAMESPACE,
            "creationInfo": {"created": "2026-12-05T00:00:00Z", "creators": ["Tool: F1 synthetic fixture"]},
            "packages": packages, "relationships": [
                {"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES", "relatedSpdxElement": row["SPDXID"]}
                for row in packages]}


def run(workspace, binary, digest, namespace=NAMESPACE, filename="inventory.spdx.json"):
    process = subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), "--syft", str(binary),
         "--sha256", digest, "--namespace", namespace, filename], capture_output=True, text=True, check=False, timeout=20,
    )
    return process.returncode, json.loads(process.stdout) if process.stdout else process.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("syft", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-syft-fixture-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        fixture = workspace / "inventory.spdx.json"
        obj = document()
        data = json.dumps(obj, sort_keys=True).encode()
        fixture.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        success, result = run(workspace, args.syft, digest)
        if success != 0 or result["package_count"] != 2 or result["coordinates_preserved"] is not True:
            raise SystemExit(f"A valid two-ecosystem SPDX inventory failed: {result}")
        wrong_namespace, namespace = run(workspace, args.syft, digest, "https://example.invalid/wrong")
        if wrong_namespace != 1 or namespace["provenance_matched"] or namespace["coordinates_preserved"] is not None:
            raise SystemExit(f"An incorrect expected namespace was accepted: {namespace}")
        wrong_hash, mismatch = run(workspace, args.syft, "0" * 64)
        if wrong_hash != 1 or mismatch["provenance_matched"]:
            raise SystemExit(f"An incorrect expected digest was accepted: {mismatch}")
        obj["packages"][1]["externalRefs"][0] = obj["packages"][0]["externalRefs"][0]
        duplicate_data = json.dumps(obj, sort_keys=True).encode()
        fixture.write_bytes(duplicate_data)
        duplicate, rejected = run(workspace, args.syft, hashlib.sha256(duplicate_data).hexdigest())
        if duplicate != 2 or "Duplicate package identity" not in rejected:
            raise SystemExit(f"Duplicate package identity was accepted: {rejected}")
        outside, invalid = run(workspace, args.syft, digest, filename="../outside.json")
        if outside != 2 or "approved workspace" not in invalid:
            raise SystemExit(f"An out-of-scope inventory was accepted: {invalid}")
        print(json.dumps({"status": "passed", "valid": {"exit": success, **result}, "wrong_namespace": wrong_namespace,
                          "wrong_digest": wrong_hash, "duplicate_identity": duplicate, "outside_workspace": outside,
                          "fixture_ecosystems": ["npm", "pypi"], "native_entry_point": "syft convert"}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
