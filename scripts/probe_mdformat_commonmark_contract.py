"""Replay the fixed offline Markdown formatting profile on inert fixtures."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools" / "mdformat-commonmark-contract" / "check.py"


def probe(wheels):
    canonical = "## Example\n\n- Alpha\n- Beta\n"
    digest = sha256(canonical.encode()).hexdigest()
    with TemporaryDirectory(prefix="f1-mdformat-probe-") as temporary:
        lab = Path(temporary)
        fixtures = lab / "fixtures"
        fixtures.mkdir()
        contract = fixtures / "sample.json"
        fence = "# Example\n\n```sh\nprintf inert\n```\n"

        def check(filename, root=wheels):
            result = subprocess.run(
                [sys.executable, "-I", "-B", str(CHECKER), "--wheels", str(root), "--workspace", str(fixtures),
                 "--contract", str(filename)],
                capture_output=True, text=True, timeout=15, check=False, cwd=lab,
            )
            return result.returncode, json.loads(result.stdout)

        outcomes = {}
        for name, source, expected, answer, status in (
            ("canonical", canonical, digest, 0, "matched"),
            ("style_drift", "##  Example\n\n*    Alpha\n* Beta\n", digest, 1, "format-drift"),
            ("wrong_expectation", canonical, "0" * 64, 1, "mismatch"),
            ("code_fence_preserved", fence, sha256(fence.encode()).hexdigest(), 0, "matched"),
            ("oversize", "x" * 16385, digest, 2, "refused"),
            ("nul_character", "bad\0", digest, 2, "refused"),
        ):
            contract.write_text(json.dumps({"markdown": source, "expected_sha256": expected}), encoding="utf-8")
            original = contract.read_bytes()
            code, report = check(contract.name)
            assert code == answer and report["status"] == status, (name, code, report)
            assert contract.read_bytes() == original
            outcomes[name] = {"exit": code, **report}
        contract.write_text('{"markdown":"original","markdown":"alternate","expected_sha256":"' + digest + '"}')
        code, report = check(contract.name)
        assert code == 2
        outcomes["duplicate_refused"] = {"exit": code, **report}
        outside = lab / "outside.json"
        outside.write_text(json.dumps({"markdown": canonical, "expected_sha256": digest}))
        (fixtures / "symlink.json").symlink_to(outside)
        (fixtures / "other").symlink_to(lab, target_is_directory=True)
        os.link(outside, fixtures / "hardlink.json")
        tampered = lab / "tampered"
        tampered.mkdir()
        member = "mdformat-1.0.0-py3-none-any.whl"
        (tampered / member).write_bytes((wheels / member).read_bytes() + b"x")
        contract.write_text(outside.read_text())
        for name, path, root in (
            ("parent_traversal", "../outside.json", wheels),
            ("symlink_refused", "symlink.json", wheels),
            ("hardlink_refused", "hardlink.json", wheels),
            ("intermediate_symlink_refused", "other/outside.json", wheels),
            ("wrong_wheel", contract.name, tampered),
        ):
            code, report = check(path, root)
            assert code == 2 and report["status"] == "refused", (name, code, report)
            outcomes[name] = {"exit": code, **report}
    return {"status": "passed", "cases": outcomes, "code_formatters": []}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheels", type=Path)
    print(json.dumps(probe(parser.parse_args().wheels.resolve(strict=True)), indent=2))
