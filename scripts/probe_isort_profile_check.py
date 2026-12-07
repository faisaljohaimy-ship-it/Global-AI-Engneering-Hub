"""Replay isort import grouping, drift, inert source and boundary cases offline."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


CORRECT = """from __future__ import annotations

import os
import pathlib

import foreign_fixture

from gaie_fixture_sdk import client

from fixture_app import api

from . import helpers

raise RuntimeError("the import checker must not execute its source")
"""
WRONG_SECTION = CORRECT.replace(
    "import foreign_fixture\n\nfrom gaie_fixture_sdk import client",
    "from gaie_fixture_sdk import client\n\nimport foreign_fixture",
)
WRONG_MEMBER = CORRECT.replace("import os\nimport pathlib", "import pathlib\nimport os")
INERT = '''from pathlib import Path

Path("/tmp/isort-check-inert-fixture").write_text("executed")
raise RuntimeError("executing this fixture is a checker defect")
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    args = parser.parse_args()
    tool = Path(__file__).resolve().parents[1] / "tools/isort-profile-check/check.py"
    cases = {}
    with tempfile.TemporaryDirectory(prefix="f1-isort-probe-") as folder:
        root = Path(folder)
        workspace = root / "workspace"
        workspace.mkdir()
        ambient = root / "ambient"
        ambient.mkdir()
        path = workspace / "fixture.py"
        env = {"HOME": str(ambient), "XDG_CONFIG_HOME": str(ambient), "PYTHONPATH": str(ambient),
               "ISORT_CONFIG_FILE": str(ambient / ".isort.cfg"),
               "LC_ALL": "C.UTF-8", "PATH": "/usr/bin:/bin"}

        def invoke(case, name=path.name, runtime=args.runtime):
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", tool, "--workspace", workspace,
                 "--runtime", runtime, name],
                capture_output=True, text=True, timeout=12, check=False, env=env,
            )
            cases[case] = {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}

        def check(case, code):
            source = code if isinstance(code, bytes) else code.encode("utf-8")
            path.write_bytes(source)
            invoke(case)
            assert path.read_bytes() == source, case

        check("matching_custom_sections", CORRECT)
        check("sdk_in_wrong_section", WRONG_SECTION)
        check("stdlib_order_drift", WRONG_MEMBER)
        check("source_is_inert", INERT)

        competing = "[settings]\nsections=FUTURE,STDLIB,GAIESDK,THIRDPARTY,FIRSTPARTY,LOCALFOLDER\nknown_gaiesdk=gaie_fixture_sdk\n"
        for directory in (root, workspace, ambient):
            (directory / ".isort.cfg").write_text(competing, encoding="utf-8")
        (workspace / "pyproject.toml").write_text('[tool.isort]\nskip_glob = ["*"]\n', encoding="utf-8")
        (ambient / "isort.py").write_text('raise RuntimeError("ambient module was imported")\n', encoding="utf-8")
        check("ambient_skip_and_settings_ignored", WRONG_SECTION)

        check("inline_bypass_refused", "# isort: off\n" + WRONG_SECTION)
        check("invalid_syntax", "import (\n")
        check("invalid_utf8", b"\xff\n")
        check("oversize_source", b" " * 16385)
        outside = root / "outside.py"
        outside.write_text(CORRECT, encoding="utf-8")
        invoke("outside_workspace", "../outside.py")
        (workspace / "symlink.py").symlink_to(outside)
        invoke("linked_source", "symlink.py")
        os.link(outside, workspace / "hardlink.py")
        invoke("hardlinked_source", "hardlink.py")
        os.mkfifo(workspace / "pipe.py")
        invoke("fifo_source", "pipe.py")

        tampered = root / "modified"
        tampered.mkdir()
        for wheel in args.runtime.glob("*.whl"):
            shutil.copyfile(wheel, tampered / wheel.name)
        with (tampered / "isort-9.0.2-py3-none-any.whl").open("ab") as file:
            file.write(b"changed fixture bytes")
        path.write_text(CORRECT, encoding="utf-8")
        invoke("tampered_sorter_wheel", runtime=tampered)

    canonical = sha256(CORRECT.encode("utf-8")).hexdigest()
    for name in ("matching_custom_sections", "sdk_in_wrong_section", "stdlib_order_drift", "ambient_skip_and_settings_ignored"):
        assert cases[name]["report"]["canonical_sha256"] == canonical, (name, cases[name], canonical)
    assert cases["matching_custom_sections"]["exit"] == 0, cases
    assert cases["source_is_inert"]["exit"] == 0, cases
    assert cases["sdk_in_wrong_section"]["exit"] == cases["stdlib_order_drift"]["exit"] == 1, cases
    assert cases["ambient_skip_and_settings_ignored"] == cases["sdk_in_wrong_section"], cases
    for name in ("inline_bypass_refused", "invalid_syntax", "invalid_utf8", "oversize_source", "outside_workspace",
                 "linked_source", "hardlinked_source", "fifo_source", "tampered_sorter_wheel"):
        assert cases[name] == {"exit": 2, "report": None}, (name, cases[name])
    print(json.dumps({"status": "passed", "version": "9.0.2", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
