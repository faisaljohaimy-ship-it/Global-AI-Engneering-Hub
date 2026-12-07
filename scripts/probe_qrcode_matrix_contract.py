"""Replay the bounded synthetic QR matrix qualification."""

import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


PYTHON = "/usr/bin/python3.13"
CHECKER = Path(__file__).resolve().parents[1] / "tools/qrcode-matrix-contract/check.py"
DIGESTS = {
    "alpha": "fb2b23181de90557911007c2781636a26707523521cbd9f45123cf77739dbd96",
    "beta": "2eab4072d9d72a827b1d44a6946141405a1a81231cb96e38ac958533cc978ac1",
}
INVARIANTS = {
    "dimensions", "boolean_modules", "quiet_zone", "finder_patterns",
    "timing_patterns", "format_words", "fixed_dark_module",
}


def contract(fixture, digest=None):
    return {"fixture": fixture, "expected_sha256": DIGESTS[fixture] if digest is None else digest}


def probe(wheel):
    cases = {}

    def check(name, request, code, artifact=wheel):
        data = request if isinstance(request, bytes) else json.dumps(request).encode()
        result = subprocess.run(
            [PYTHON, "-I", "-B", str(CHECKER), "--wheel", str(artifact)],
            input=data, capture_output=True, timeout=12, check=False,
        )
        paper = json.loads(result.stdout)
        assert result.returncode == code, (name, result.returncode, paper)
        assert paper["status"] == {0: "matched", 1: "matrix-mismatch", 2: "refused"}[code]
        if code in (0, 1):
            assert paper["matrix_sha256"] == DIGESTS[request["fixture"]]
            assert paper["version"] == "8.2" and paper["qr_version"] == 1
            assert paper["quiet_zone_width"] == 4 and paper["matrix_size"] == 29
            assert paper["error_correction"] == "M" and paper["mask_pattern"] == 2
            assert set(paper["invariants"]) == INVARIANTS and all(paper["invariants"].values())
            assert not paper["render_backend_imported"]
        cases[name] = {"exit": code, **paper}

    check("known_alpha_matrix", contract("alpha"), 0)
    check("known_beta_matrix", contract("beta"), 0)
    check("unexpected_matrix_digest", contract("alpha", "0" * 64), 1)
    check("wrong_fixture_digest", contract("beta", DIGESTS["alpha"]), 1)
    for name, request in (
        ("raw_data", {**contract("alpha"), "data": "ARBITRARY INPUT"}),
        ("output_path", {**contract("alpha"), "output": "unapproved.png"}),
        ("override_qr_version", {**contract("alpha"), "qr_version": 2}),
        ("override_mask", {**contract("alpha"), "mask": 1}),
        ("unknown_fixture", {**contract("alpha"), "fixture": "unapproved"}),
        ("wrong_fixture_type", {**contract("alpha"), "fixture": True}),
        ("invalid_digest", contract("alpha", "not-a-digest")),
        ("uppercase_digest", contract("alpha", DIGESTS["alpha"].upper())),
        ("malformed_json", b'{"fixture":'),
        ("duplicate_key", b'{"fixture":"alpha","fixture":"beta","expected_sha256":"bad"}'),
        ("oversized_request", b" " * 513),
    ):
        check(name, request, 2)
    with TemporaryDirectory(prefix="f1-qrcode-artifact-controls-") as directory:
        altered = Path(directory) / wheel.name
        altered.write_bytes(wheel.read_bytes() + b"modified")
        check("altered_wheel", contract("alpha"), 2, artifact=altered)
        altered.unlink()
        altered.symlink_to(wheel)
        check("linked_wheel", contract("alpha"), 2, artifact=altered)
        altered.unlink()
        copy = Path(directory) / "copy.whl"
        copy.write_bytes(wheel.read_bytes())
        os.link(copy, altered)
        check("hardlinked_wheel", contract("alpha"), 2, artifact=altered)
    return {"status": "passed", "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    print(json.dumps(probe(parser.parse_args().wheel.resolve(strict=True)), indent=2))
