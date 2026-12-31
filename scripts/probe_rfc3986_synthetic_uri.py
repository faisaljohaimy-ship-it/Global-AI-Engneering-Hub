"""Replay pinned RFC3986 syntax normalization on fixed non-routable URI fixtures."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


TOOL = Path(__file__).resolve().parents[1] / "tools/rfc3986-synthetic-uri/check.py"
WHEEL = "rfc3986-2.0.0-py2.py3-none-any.whl"
REFERENCE = "https://fixture.example/a/c%2F?q=%3A#marker-%AF"


def fixture(uri, expected=REFERENCE):
    return {"synthetic_fixture": "f1-rfc3986-uri-v1", "uri": uri, "expected_normalized": expected}


def call(wheels, workspace, selected, exit_code, expected):
    run = subprocess.run(
        [sys.executable, "-I", "-B", TOOL, "--wheels", wheels, "--workspace", workspace,
         "--fixture", selected],
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
        capture_output=True, check=False, timeout=12,
    )
    report = json.loads(run.stdout)
    if run.returncode != exit_code or any(report.get(key) != value for key, value in expected.items()):
        raise RuntimeError(f"Unexpected result for {selected}: {run.returncode} {report}")
    return {"exit": run.returncode, "report": report}


def to_bytes(value):
    return value if isinstance(value, bytes) else json.dumps(value, sort_keys=True).encode("utf-8")


def replay(wheels, project):
    formats = {
        "canonical_components": (fixture("HTTPS://FIXTURE.Example/a/./b/../c%2f?q=%3a#marker-%af"), REFERENCE),
        "trailing_dot_segment": (fixture("HTTP://FIXTURE.INVALID/a/./b/..", "http://fixture.invalid/a/"),
                                 "http://fixture.invalid/a/"),
        "escaped_separator_and_point": (fixture("https://fixture.example/a%2fb/%2e?q=3&q=1",
                                                "https://fixture.example/a%2Fb/%2E?q=3&q=1"),
                                        "https://fixture.example/a%2Fb/%2E?q=3&q=1"),
        "host_only": (fixture("https://Fixture.Example", "https://fixture.example"), "https://fixture.example"),
        "upper_scheme_wrong_expected": (fixture("HTTPS://fixture.example/a", "HTTPS://fixture.example/a"),
                                        "https://fixture.example/a"),
        "wrong_path_expected": (fixture("https://fixture.example/a", "https://fixture.example/b"),
                                "https://fixture.example/a"),
    }
    cases = {}
    for name, (original, normalized) in formats.items():
        selected = f"{name}.json"
        data = to_bytes(original)
        (project / selected).write_bytes(data)
        matched = original["expected_normalized"] == normalized
        result = call(wheels, project, selected, int(not matched), {
            "status": "matched" if matched else "normalization-mismatch",
            "normalized": normalized, "rfc3986": "2.0.0", "network_interfaces": ["lo"],
        })
        cases[name] = {**result, "fixture_sha256": hashlib.sha256(data).hexdigest()}

    refusals = {
        "missing_marker": {"uri": REFERENCE, "expected_normalized": REFERENCE},
        "relative_uri": fixture("/a"),
        "unknown_host": fixture("https://unknown.example/a"),
        "external_expected_host": fixture(REFERENCE, "https://unknown.example/a"),
        "local_address": fixture("http://127.0.0.1/a"),
        "invalid_scheme": fixture("ftp://fixture.example/a"),
        "explicit_port": fixture("https://fixture.example:443/a"),
        "userinfo_authority": fixture("https://label@fixture.example/a"),
        "malformed_escape": fixture("https://fixture.example/a%1G"),
        "unencoded_backslash": fixture("https://fixture.example/a\\local"),
        "unicode_in_uri": fixture("https://fixture.example/ملف"),
        "oversized_uri": fixture("https://fixture.example/" + "a" * 240),
        "malformed_json": b'{"synthetic_fixture":',
        "duplicate_key": b'{"uri":"first","uri":"second"}',
        "oversized_fixture": b" " * 2049,
    }
    for name, value in refusals.items():
        selected = f"{name}.json"
        data = to_bytes(value)
        (project / selected).write_bytes(data)
        result = call(wheels, project, selected, 2, {"status": "refused"})
        cases[name] = {**result, "fixture_sha256": hashlib.sha256(data).hexdigest()}

    outside = project.parent / "outside.json"
    outside.write_bytes((project / "canonical_components.json").read_bytes())
    (project / "external-link.json").symlink_to(outside)
    (project / "external-dir").symlink_to(project.parent, target_is_directory=True)
    (project / "hardlink.json").hardlink_to(outside)
    os.mkfifo(project / "pipe.json")
    for name, selected in {
        "parent_traversal": "../outside.json",
        "absolute_path": outside,
        "fixture_symlink": "external-link.json",
        "parent_symlink": "external-dir/outside.json",
        "fixture_hardlink": "hardlink.json",
        "fixture_fifo": "pipe.json",
    }.items():
        cases[name] = call(wheels, project, selected, 2, {"status": "refused"})

    bad_wheels = project.parent / "bad-wheels"
    bad_wheels.mkdir()
    (bad_wheels / WHEEL).write_bytes((wheels / WHEEL).read_bytes() + b"\nchanged")
    cases["wheel_sha256_mismatch"] = call(bad_wheels, project, "canonical_components.json", 2, {
        "status": "refused", "reason": "Expected the exact reviewed RFC3986 wheel",
    })
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="f1-rfc3986-probe-") as temporary:
        project = Path(temporary, "project")
        project.mkdir()
        cases = replay(args.wheels, project)
    print(json.dumps({"status": "passed", "cases": cases}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
