"""Exercise the pinned POSIX formatting, refusal, and scope cases."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECK = Path(__file__).resolve().parents[1] / "tools/shfmt-posix-format/check.py"
FORMATTED = b'if true; then\n  printf "%s\\n" ok\nfi\n'


def inspect(workspace, script, binary):
    run = subprocess.run(
        [sys.executable, "-I", "-B", str(CHECK), "--shfmt", str(binary),
         "--workspace", str(workspace), "--script", script],
        capture_output=True, check=False, text=True, timeout=12,
    )
    assert not run.stderr, run.stderr
    return {"exit": run.returncode, **json.loads(run.stdout)}


def probe(binary):
    with TemporaryDirectory(prefix="f1-shfmt-probe-") as private:
        root = Path(private)
        workspace = root / "fixtures"
        workspace.mkdir()
        marker = root / "unexpected-shell-activity"
        files = {
            "matched.sh": FORMATTED,
            "spacing.sh": FORMATTED.replace(b"  printf", b"    printf"),
            "bash-array.sh": b"items=(first second)\n",
            "invalid-utf8.sh": b"printf '\xff'\n",
            "inert.sh": f'printf "%s\\n" "$(printf ran >\'{marker}\')"\n'.encode(),
            "wide.sh": b" " * (64 * 1024 + 1),
            ".editorconfig": b"root = true\n[*]\nindent_style = tab\n",
        }
        for name, content in files.items():
            (workspace / name).write_bytes(content)
        outside = root / "outside.sh"
        outside.write_bytes(FORMATTED)
        (workspace / "link.sh").symlink_to(outside)
        (workspace / "linked-parent").symlink_to(root, target_is_directory=True)
        os.link(outside, workspace / "hardlink.sh")
        fake_binary = root / "fake-shfmt"
        fake_binary.write_bytes(b"incorrect digest")
        cases = {
            "fixed_posix_profile": ("matched.sh", 0, "matched"),
            "actual_formatting_drift": ("spacing.sh", 1, "formatting-mismatch"),
            "non_posix_array": ("bash-array.sh", 2, "refused"),
            "invalid_source_encoding": ("invalid-utf8.sh", 2, "refused"),
            "source_not_executed": ("inert.sh", 0, "matched"),
            "input_byte_limit": ("wide.sh", 2, "refused"),
            "outside_workspace": ("../outside.sh", 2, "refused"),
            "external_symlink": ("link.sh", 2, "refused"),
            "external_directory_symlink": ("linked-parent/outside.sh", 2, "refused"),
            "external_hardlink": ("hardlink.sh", 2, "refused"),
            "wrong_binary_digest": ("matched.sh", 2, "refused"),
        }
        results = {}
        for key, (script, exit_code, status) in cases.items():
            source = fake_binary if key == "wrong_binary_digest" else binary
            result = inspect(workspace, script, source)
            assert (result["exit"], result["status"]) == (exit_code, status), (key, result)
            assert "printf" not in json.dumps(result) and str(root) not in json.dumps(result)
            results[key] = result
        assert not marker.exists()
        assert all((workspace / name).read_bytes() == content for name, content in files.items())
        return {"status": "passed", "cases": results, "inputs_unchanged": True,
                "binary_sha256": sha256(binary.read_bytes()).hexdigest(), "shell_executed": False}


if __name__ == "__main__":
    print(json.dumps(probe(Path(sys.argv[1]).resolve()), sort_keys=True))
