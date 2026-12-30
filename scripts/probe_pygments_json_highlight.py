"""Replay Pygments highlighting using only synthetic JSON fixtures."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools" / "pygments-json-highlight" / "check.py"


def run(wheel):
    cases = [
        ("escaped_literal", '{"label":"<&>","count":2}\n', 2, 0),
        ("nested_keys", '{"outer":[{"inner":true},null]}', 2, 0),
        ("wrong_count", '{"label":"<&>","count":2}', 3, 1),
        ("duplicated_key", '{"label":0,"label":1}', 2, 2),
        ("malformed_json", '{"x":[1,}', 1, 2),
        ("oversize", json.dumps({"body": "x" * 8192}), 1, 2),
    ]
    outcomes = {}
    with TemporaryDirectory(prefix="f1-pygments-test-") as location:
        root = Path(location)
        workspace = root / "fixtures"
        workspace.mkdir()

        def check(path, artifact=wheel):
            process = subprocess.run(
                [sys.executable, "-I", "-B", str(CHECKER), "--wheel", str(artifact),
                 "--workspace", str(workspace), "--contract", str(path)],
                capture_output=True, text=True, timeout=15, check=False,
            )
            return process.returncode, json.loads(process.stdout)

        for name, document, properties, expected in cases:
            path = workspace / "fixture.json"
            path.write_text(json.dumps({"document": document, "expected_properties": properties}), encoding="utf-8")
            original = path.read_bytes()
            exit_code, report = check(path.name)
            assert exit_code == expected, (name, exit_code, report)
            assert path.read_bytes() == original
            if exit_code != 2:
                assert "html_sha256" in report and document not in json.dumps(report)
            outcomes[name] = {"exit": exit_code, **report}
        path.write_text('{"document":"{}","expected_properties":0}', encoding="utf-8")
        outside = root / "outside.json"
        outside.write_bytes(path.read_bytes())
        alternate = workspace / "linked.json"
        alternate.symlink_to(outside)
        hardlink = workspace / "hardlink.json"
        os.link(outside, hardlink)
        outside_directory = workspace / "linked-directory"
        outside_directory.symlink_to(root, target_is_directory=True)
        inside = workspace / "inside"
        inside.mkdir()
        (inside / "fixture.json").write_bytes(path.read_bytes())
        inside_link = workspace / "inside-link"
        inside_link.symlink_to(inside, target_is_directory=True)
        forged = root / "forged.whl"
        forged.write_bytes(wheel.read_bytes() + b"x")
        for name, target, artifact in (
            ("outside_workspace", Path("../outside.json"), wheel),
            ("symlink", alternate.name, wheel),
            ("hardlink", hardlink.name, wheel),
            ("intermediate_symlink", Path("linked-directory/outside.json"), wheel),
            ("inside_directory_symlink", Path("inside-link/fixture.json"), wheel),
            ("wrong_wheel", path.name, forged),
        ):
            exit_code, report = check(target, artifact)
            assert exit_code == 2, (name, report)
            outcomes[name] = {"exit": exit_code, **report}
    return {"status": "passed", "cases": outcomes}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    print(json.dumps(run(parser.parse_args().wheel.resolve(strict=True)), indent=2))
