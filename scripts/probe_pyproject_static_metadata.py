"""Run the pinned PEP 621 checker against safe and refusing fixtures."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools/pyproject-static-metadata/check.py"
WHEELS = ("pyproject_metadata-0.12.1-py3-none-any.whl", "packaging-26.4-py3-none-any.whl")
VALID = """[build-system]
requires = []
build-backend = "fixture_backend.must_not_import"
[project]
name = "f1-synthetic-fixture"
version = "2.0RC1"
requires-python = ">=3.11"
dependencies = ["fixture-base>=1"]
[project.optional-dependencies]
ci = ["fixture-check>=2"]
"""


def probe(wheelhouse):
    cases = {}
    with TemporaryDirectory(prefix="f1-pyproject-probe-") as private:
        root = Path(private)
        source = root / "input.toml"

        def check(name, code, *, wheels=wheelhouse, input_path=source):
            child = subprocess.run(
                ["/usr/bin/python3.13", "-I", "-B", str(CHECKER), "--input", str(input_path),
                 "--wheels", str(wheels)],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=12, check=False,
                env={"PATH": "/usr/bin:/bin"},
            )
            assert child.returncode == code and not child.stderr, (name, child.stdout, child.stderr)
            result = json.loads(child.stdout)
            assert result["status"] == {0: "valid", 1: "invalid", 2: "refused"}[code], name
            if code < 2:
                assert result["isolation"] == {"filesystem": True, "network": True}
                assert result["input_sha256"] == sha256(input_path.read_bytes()).hexdigest()
            cases[name] = {"exit": code, **result}
            return result

        source.write_text(VALID, encoding="utf-8")
        result = check("inline_core_metadata", 0)
        assert (result["name"], result["version"], result["requires_python"]) == (
            "f1-synthetic-fixture", "2.0rc1", ">=3.11",
        )
        assert (result["requires_dist_headers"], result["extras_headers"]) == (2, 1)

        static_header = '[project]\nname = "f1-synthetic"\n'
        static_fields = static_header + 'version = "1.0"\n'
        invalid = {
            "empty_name": ('[project]\nname = ""\nversion = "1.0"\n', "invalid-project-name"),
            "invalid_version": (static_header + 'version = "not-a-version"\n', "invalid-project-metadata"),
            "unknown_field": (static_fields + 'made-up = "value"\n', "invalid-project-metadata"),
            "invalid_extra": (
                static_fields + '[project.optional-dependencies]\n"ci extra" = []\n', "invalid-extra-name",
            ),
            "alias_extra": (
                static_fields + '[project.optional-dependencies]\nCI_Extra = []\nci-extra = []\n', "duplicate-extra-name",
            ),
            "reserved_script_group": (
                static_fields + '[project.entry-points.console_scripts]\nfixture = "fixture:main"\n',
                "reserved-entry-point-group",
            ),
            "reserved_gui_group": (
                static_fields + '[project.entry-points.gui_scripts]\nfixture = "fixture:main"\n',
                "reserved-entry-point-group",
            ),
            "file_readme": (static_fields + 'readme = "elsewhere.md"\n', "file-metadata-out-of-scope"),
            "file_license": (static_fields + 'license = {file = "license.txt"}\n', "file-metadata-out-of-scope"),
            "license_glob": (static_fields + 'license-files = ["licenses/*"]\n', "file-metadata-out-of-scope"),
            "dynamic_version": (static_header + 'dynamic = ["version"]\n', "dynamic-metadata-out-of-scope"),
            "invalid_toml": ('[project\n', "invalid-toml"),
        }
        for name, (fixture, reason) in invalid.items():
            source.write_text(fixture, encoding="utf-8")
            assert check(name, 1)["reason"] == reason, name

        source.write_text(VALID, encoding="utf-8")
        alias = root / "alias.toml"
        alias.symlink_to(source)
        check("symbolic_input", 2, input_path=alias)
        fake = root / "wheels"
        fake.mkdir()
        check("missing_wheel", 2, wheels=fake)
        data = (wheelhouse / WHEELS[0]).read_bytes()
        (fake / WHEELS[0]).write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        (fake / WHEELS[1]).write_bytes((wheelhouse / WHEELS[1]).read_bytes())
        check("modified_wheel_same_length", 2, wheels=fake)
    return {"status": "passed", "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheels", type=Path)
    print(json.dumps(probe(parser.parse_args().wheels.resolve(strict=True)), indent=2))
