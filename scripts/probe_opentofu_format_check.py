"""Replay the OpenTofu fixture formatter and its failure boundaries."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


CASES = {
    "canonical": (b'locals {\n  replicas = 2\n  env      = "fixture"\n}\n', 0, "formatted", 0),
    "style_drift": (b'locals {\nreplicas=2\n  env="fixture"\n}\n', 1, "formatting-required", 3),
    "malformed": (b"locals {\n  replicas =\n}\n", 1, "invalid-hcl", 2),
    "syntactically_valid_unevaluated_expression": (
        b'locals {\n  untouched = file("/not-mounted/synthetic-fixture.txt")\n}\n',
        0, "formatted", 0,
    ),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    args = parser.parse_args()
    runtime = args.runtime.resolve(strict=True)
    tool = Path(__file__).resolve().parents[1] / "tools/opentofu-format-check/check.py"
    with tempfile.TemporaryDirectory(prefix="f1-opentofu-fmt-probe-") as folder:
        root = Path(folder)
        workspace = root / "fixture"
        workspace.mkdir()
        outside = root / "outside.tf"
        outside.write_bytes(CASES["canonical"][0])
        (workspace / "outside-link.tf").symlink_to(outside)
        os.link(outside, workspace / "outside-hardlink.tf")
        (workspace / "over-limit.tf").write_bytes(b" " * (32 * 1024 + 1))
        (workspace / "not-utf8.tf").write_bytes(b"\xff")
        unverified = root / "unverified"
        unverified.mkdir()
        (unverified / "tofu").write_bytes(b"unverified synthetic runtime fixture")
        tampered = root / "tampered"
        tampered.mkdir()
        with (tampered / "tofu").open("xb") as fake:
            fake.truncate((runtime / "tofu").stat().st_size)

        def execute(filename, binary=runtime):
            run = subprocess.run(
                [sys.executable, "-I", "-B", str(tool), "--runtime", str(binary), "--workspace",
                 str(workspace), "--fixture", filename], capture_output=True, text=True,
                check=False, timeout=15, env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": folder},
            )
            return {"exit": run.returncode, "report": json.loads(run.stdout)}

        cases = {}
        for name, (data, expected_exit, status, native_exit) in CASES.items():
            fixture = workspace / f"{name}.tf"
            fixture.write_bytes(data)
            result = execute(fixture.name)
            assert result == {
                "exit": expected_exit,
                "report": {"status": status, "version": "1.13.11", "native_exit": native_exit,
                           "hcl_sha256": sha256(data).hexdigest()},
            }, result
            assert fixture.read_bytes() == data, fixture
            cases[name] = result
        for name, filename in (
            ("outside_workspace", "../outside.tf"),
            ("symlink", "outside-link.tf"),
            ("hardlink", "outside-hardlink.tf"),
            ("oversized", "over-limit.tf"),
            ("invalid_utf8", "not-utf8.tf"),
        ):
            result = execute(filename)
            assert result["exit"] == 2 and result["report"]["status"] == "unavailable", result
            cases[name] = {"exit": result["exit"], "report": {"status": result["report"]["status"]}}
        result = execute("canonical.tf", unverified)
        assert result["exit"] == 2 and result["report"]["status"] == "unavailable", result
        cases["runtime_mismatch"] = result
        changed = execute("canonical.tf", tampered)
        assert changed == {
            "exit": 2,
            "report": {"status": "unavailable", "reason": "OpenTofu executable digest does not match the reviewed release"},
        }, changed
        cases["same_size_tampered_runtime"] = changed
        assert sorted(entry.name for entry in workspace.iterdir()) == sorted(
            [f"{name}.tf" for name in CASES] +
            ["outside-link.tf", "outside-hardlink.tf", "over-limit.tf", "not-utf8.tf"]
        )
    print(json.dumps({"status": "passed", "version": "1.13.11", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
