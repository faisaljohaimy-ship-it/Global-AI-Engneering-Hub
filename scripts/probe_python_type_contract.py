"""Replay static Python annotation inference without executing either sample."""

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


def run_case(adapter, binary, workspace, filename):
    return subprocess.run(
        [sys.executable, "-I", "-B", adapter, binary, workspace, filename],
        cwd=workspace, env={"HOME": str(workspace), "LANG": "C.UTF-8"},
        capture_output=True, text=True, timeout=10, check=False,
    )


def outcome(result):
    return {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}


def main():
    binary = Path(sys.argv[1]).resolve(strict=True)
    adapter = Path(__file__).resolve().parent.parent / "tools/python-type-contract/check.py"
    sample = 'def status_label() -> str:\n    return %s\nraise RuntimeError("fixture must never execute")\n'
    with TemporaryDirectory(prefix="gaie-ty-probe-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        (workspace / "ty.toml").write_text("project configuration must never load", encoding="utf-8")
        files = {
            "valid": ("valid.py", sample % '"ready"'),
            "incompatible": ("incompatible.py", sample % "503"),
            "outside": ("../outside.py", sample % '"ready"'),
            "invalid_file": ("invalid.txt", sample % '"ready"'),
        }
        cases = {}
        for name, (filename, source) in files.items():
            (workspace / filename).write_text(source, encoding="utf-8")
            cases[name] = outcome(run_case(adapter, binary, workspace, filename))

        source_name = "valid.py"
        source = workspace / source_name
        (workspace / "linked.py").symlink_to(source)
        (workspace / "linked-dir").symlink_to(workspace, target_is_directory=True)
        binary_link = workspace / "linked-ty"
        binary_link.symlink_to(binary)
        cases["linked_binary"] = outcome(run_case(adapter, binary_link, workspace, source_name))
        cases["linked_source"] = outcome(run_case(adapter, binary, workspace, "linked.py"))
        cases["linked_parent"] = outcome(run_case(adapter, binary, workspace, "linked-dir/valid.py"))

        writable_binary = workspace / "writable-ty"
        shutil.copyfile(binary, writable_binary)
        writable_binary.chmod(0o700)
        refused_binary = run_case(adapter, writable_binary, workspace, source_name)
        assert "executable must be read-only" in refused_binary.stderr, refused_binary.stderr
        cases["writable_binary"] = outcome(refused_binary)
        writable_source = workspace / "world-writable.py"
        writable_source.write_bytes(source.read_bytes())
        writable_source.chmod(0o666)
        refused_source = run_case(adapter, binary, workspace, writable_source.name)
        assert "must not be group- or world-writable" in refused_source.stderr, refused_source.stderr
        cases["writable_source"] = outcome(refused_source)

        # After checking the trusted bytes, remove the original name. Only the
        # opened descriptor can launch the verified executable at that point.
        writable_binary.chmod(0o500)
        spec = importlib.util.spec_from_file_location("type_contract_check", adapter)
        verifier = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(verifier)
        with verifier.verified_binary(writable_binary) as descriptor:
            writable_binary.rename(workspace / "moved-ty")
            code, report = verifier.check(descriptor, ".py", source.read_bytes())
        cases["opened_descriptor_survives_rename"] = {"exit": code, "report": report}

    assert cases["valid"] == {"exit": 0, "report": {"version": "1.1.0", "diagnostic_count": 0, "diagnostics": []}}, cases
    assert cases["incompatible"]["exit"] == 1, cases
    assert cases["incompatible"]["report"]["diagnostics"] == [
        {"rule": "invalid-explicit-return", "line": 2, "column": 12},
    ], cases
    assert cases["opened_descriptor_survives_rename"] == cases["valid"], cases
    for name in ("outside", "invalid_file", "linked_binary", "linked_source", "linked_parent", "writable_binary", "writable_source"):
        assert cases[name] == {"exit": 2, "report": None}, cases
    print(json.dumps({"status": "passed", "version": "1.1.0", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
