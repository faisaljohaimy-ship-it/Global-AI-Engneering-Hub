"""Exercise a synthetic contextual GNU MO catalogue and its refusal paths."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECK = Path(__file__).resolve().parents[1] / "tools/polib-mo-runtime/check.py"
WHEEL = "polib-1.2.0-py2.py3-none-any.whl"
CANONICAL = "203f7976a7b39bbfef4bdc4d1cb241dad844292f6ed0e786e736fdedaba45a17"
COLLAPSED = "216664eef163af49dcfb8535c01f777da76deaf3f38439e7b3e36f7c934ac874"


def invoke(wheel, digest, fixture):
    return subprocess.run(
        [sys.executable, "-I", "-B", str(CHECK), "--wheel", str(wheel),
         "--fixture", fixture, "--expected-sha256", digest],
        capture_output=True, text=True, timeout=20, check=False, env={"PATH": "/usr/bin:/bin"},
    )


def check_case(name, wheel, digest, fixture, expected_exit, expected_report):
    result = invoke(wheel, digest, fixture)
    actual_report = json.loads(result.stdout)
    if result.returncode != expected_exit or not expected_report.items() <= actual_report.items():
        raise RuntimeError(f"Unexpected case result: {name} [{result.returncode}] {actual_report}")
    return {"case": name, "exit": result.returncode, "report": actual_report}


def semantic_cases(wheel):
    stable = {"version": "1.2.0", "lookup_checks": 17}
    wrong_digest = "0" * 64
    return [
        check_case("context-and-arabic-plurals", wheel, CANONICAL, "canonical", 0, {
            **stable, "status": "matched", "mo_sha256": CANONICAL,
            "expected_digest_matched": True, "failed_lookups": [],
        }),
        check_case("wrong-digest-detected", wheel, wrong_digest, "canonical", 1, {
            **stable, "status": "mismatch", "mo_sha256": CANONICAL,
            "expected_digest_matched": False, "failed_lookups": [],
        }),
        check_case("valid-mo-with-regressed-context", wheel, COLLAPSED, "collapsed-context", 1, {
            **stable, "status": "mismatch", "mo_sha256": COLLAPSED,
            "expected_digest_matched": True, "failed_lookups": ["status_context"],
        }),
    ]


def refusal_cases(wheel):
    refused = {"status": "refused"}
    results = [check_case("malformed-digest-refused", wheel, "BAD", "canonical", 2, refused)]
    unknown_fixture = invoke(wheel, CANONICAL, "operator-supplied.po")
    if unknown_fixture.returncode != 2 or unknown_fixture.stdout or "invalid choice" not in unknown_fixture.stderr:
        raise RuntimeError("Expected the worker to refuse a caller-supplied PO source")
    results.append({"case": "unlisted-po-source-refused", "exit": 2,
                    "report": {"status": "refused", "reason": "Fixture choice is restricted"}})
    with TemporaryDirectory(prefix="f1-polib-probe-") as temporary:
        root = Path(temporary)
        for branch in ("changed", "symlink", "hardlink"):
            (root / branch).mkdir()
        changed = root / "changed" / WHEEL
        contents = wheel.read_bytes()
        changed.write_bytes(contents + b"changed")
        link = root / "symlink" / WHEEL
        link.symlink_to(wheel.absolute())
        copy = root / "copy.whl"
        copy.write_bytes(contents)
        hardlink = root / "hardlink" / WHEEL
        hardlink.hardlink_to(copy)
        results.extend([
            check_case("changed-wheel-refused", changed, CANONICAL, "canonical", 2, refused),
            check_case("symlink-wheel-refused", link, CANONICAL, "canonical", 2, refused),
            check_case("hardlink-wheel-refused", hardlink, CANONICAL, "canonical", 2, refused),
        ])
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps({"status": "passed", "cases": semantic_cases(args.wheel) + refusal_cases(args.wheel)},
                     indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
