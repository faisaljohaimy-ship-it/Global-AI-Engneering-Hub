"""Replay the actual Hadolint report and scope controls on synthetic Dockerfiles."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECK = Path(__file__).resolve().parents[1] / "tools/hadolint-dockerfile-policy/check.py"
CLEAN = b'FROM scratch\nCOPY application /usr/local/bin/application\nENTRYPOINT ["/usr/local/bin/application"]\n'


def inspect(workspace, dockerfile, binary):
    process = subprocess.run(
        [sys.executable, "-I", "-B", str(CHECK), "--workspace", str(workspace),
         "--dockerfile", dockerfile, "--hadolint", str(binary)], capture_output=True, text=True,
        timeout=12, check=False,
    )
    assert not process.stderr, process.stderr
    return {"exit": process.returncode, **json.loads(process.stdout)}


def probe(binary):
    with TemporaryDirectory(prefix="f1-hadolint-probe-") as private:
        root = Path(private)
        workspace = root / "fixtures"
        workspace.mkdir()
        marker = root / "dockerfile-ran-incorrectly"
        inputs = {
            "Clean": CLEAN,
            "Drift": b"FROM alpine\nCMD echo hello\n",
            "Pragma": b'# hadolint ignore=DL3006\nFROM alpine\nENTRYPOINT ["/bin/true"]\n',
            "Malformed": b"NOTADOCKERFILEINSTRUCTION value\n",
            "InertRun": (
                f'FROM alpine:3.21.3\nRUN printf ran >\'{marker}\'\n'
                'USER 1234\nCMD ["/bin/true"]\n'
            ).encode(),
            "InvalidUtf8": b"FROM scratch\n# \xff\n",
            "EmbeddedNul": b"FROM scratch\n# \0\n",
            "Large": b" " * (32 * 1024 + 1),
            ".hadolint.yaml": b"ignored:\n  - DL3006\n  - DL3025\n",
        }
        for name, data in inputs.items():
            (workspace / name).write_bytes(data)
        parent = root / "Outside"
        parent.write_bytes(CLEAN)
        (workspace / "Link").symlink_to(parent)
        (workspace / "LinkedParent").symlink_to(root, target_is_directory=True)
        os.link(parent, workspace / "Hardlink")
        mismatch = root / "incorrect-runtime"
        with mismatch.open("xb") as handle:
            handle.truncate(binary.stat().st_size)
        cases = (
            ("clean_fixture", "Clean", 0, "clean", set()),
            ("untagged_image_and_shell_form", "Drift", 1, "findings", {"DL3006", "DL3025"}),
            ("ignore_pragma_cannot_suppress", "Pragma", 1, "findings", {"DL3006"}),
            ("actual_parser_diagnostic", "Malformed", 1, "findings", {"DL1000"}),
            ("run_instruction_not_executed", "InertRun", 0, "clean", set()),
            ("invalid_utf8", "InvalidUtf8", 2, "refused", set()),
            ("nul_rejected", "EmbeddedNul", 2, "refused", set()),
            ("file_limit", "Large", 2, "refused", set()),
            ("outside_workspace", "../Outside", 2, "refused", set()),
            ("external_file_symlink", "Link", 2, "refused", set()),
            ("external_directory_symlink", "LinkedParent/Outside", 2, "refused", set()),
            ("external_hardlink", "Hardlink", 2, "refused", set()),
            ("same_size_wrong_digest", "Clean", 2, "refused", set()),
        )
        outcomes = {}
        for key, dockerfile, expected_exit, status, rules in cases:
            report = inspect(workspace, dockerfile, mismatch if key == "same_size_wrong_digest" else binary)
            assert (report["exit"], report["status"]) == (expected_exit, status), (key, report)
            assert {finding["rule"] for finding in report.get("findings", [])} == rules, (key, report)
            assert "message" not in json.dumps(report) and str(root) not in json.dumps(report)
            outcomes[key] = report
        assert not marker.exists()
        assert all((workspace / name).read_bytes() == data for name, data in inputs.items())
        return {"status": "passed", "cases": outcomes, "inputs_unchanged": True,
                "binary_sha256": sha256(binary.read_bytes()).hexdigest(), "dockerfile_executed": False}


if __name__ == "__main__":
    print(json.dumps(probe(Path(sys.argv[1]).resolve()), sort_keys=True))
