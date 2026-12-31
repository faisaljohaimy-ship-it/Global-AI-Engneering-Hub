"""Replay delivered and excluded synthetic subjects using the pinned offline server."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def case(subject, delivered):
    return {"subject": subject, "delivered": delivered}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    runtime = parser.parse_args().runtime.resolve(strict=True)
    tool = Path(__file__).resolve().parents[1] / "tools/nats-subject-delivery/check.py"
    fixtures = {
        "exact_subject": {"subscription": "fixture.orders.created", "cases": [
            case("fixture.orders.created", True), case("fixture.orders.updated", False),
            case("fixture.orders.created.extra", False),
        ]},
        "one_token_wildcard": {"subscription": "fixture.orders.*", "cases": [
            case("fixture.orders.created", True), case("fixture.orders.updated", True),
            case("fixture.orders", False), case("fixture.orders.created.extra", False),
            case("fixture.audit.created", False),
        ]},
        "delivery_mismatch": {"subscription": "fixture.orders.created", "cases": [
            case("fixture.orders.created", False), case("fixture.orders.updated", True),
        ]},
        "unknown_wildcard": {"subscription": "fixture.orders.>", "cases": [
            case("fixture.orders.created", True),
        ]},
        "unreviewed_prefix": {"subscription": "fixture.orders.created", "cases": [
            case("audit.orders.created", False),
        ]},
        "wildcard_publication": {"subscription": "fixture.orders.created", "cases": [
            case("fixture.orders.*", True),
        ]},
        "duplicate_publication": {"subscription": "fixture.orders.created", "cases": [
            case("fixture.orders.created", False), case("fixture.orders.created", True),
        ]},
    }
    results = {}
    with TemporaryDirectory(prefix="f1-nats-probe-") as temporary:
        root = Path(temporary)
        workspace = root / "workspace"
        workspace.mkdir()
        test_file = workspace / "fixture.json"

        def invoke(label, path=test_file.name, binary=runtime):
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(tool), "--runtime", str(binary),
                 "--workspace", str(workspace), path],
                capture_output=True, text=True, check=False, timeout=14,
                env={"PATH": "/usr/bin:/bin", "HOME": str(root), "LC_ALL": "C.UTF-8"},
            )
            results[label] = {"exit": result.returncode,
                              "report": json.loads(result.stdout) if result.stdout else None}

        for name, fixture in fixtures.items():
            original = json.dumps(fixture)
            test_file.write_text(original, encoding="utf-8")
            invoke(name)
            assert test_file.read_text(encoding="utf-8") == original, name
        original = json.dumps(fixtures["exact_subject"])
        duplicate = original.replace('"subscription":', '"subscription": "fixture.orders.updated", "subscription":', 1)
        test_file.write_text(duplicate, encoding="utf-8")
        invoke("duplicate_json_key")
        outside = root / "outside.json"
        outside.write_text(original, encoding="utf-8")
        invoke("outside_workspace", "../outside.json")
        (workspace / "link.json").symlink_to(outside)
        invoke("symlink_fixture", "link.json")
        os.link(outside, workspace / "hardlink.json")
        invoke("hardlink_fixture", "hardlink.json")
        test_file.write_text(original, encoding="utf-8")
        altered = root / "altered-runtime"
        altered.mkdir()
        with (altered / "nats-server").open("xb") as tampered:
            tampered.truncate((runtime / "nats-server").stat().st_size)
        invoke("same_size_tampered_runtime", binary=altered)

    for name in ("exact_subject", "one_token_wildcard"):
        report = results[name]["report"]
        assert results[name]["exit"] == 0 and report["matched"] is True, (name, report)
        assert report["loopback_only"] is True, (name, report)
        assert [{k: row[k] for k in ("subject", "delivered")} for row in report["observations"]] == fixtures[name]["cases"]
    observed = results["delivery_mismatch"]
    assert observed["exit"] == 1 and observed["report"]["matched"] is False, observed
    assert [row["delivered"] for row in observed["report"]["observations"]] == [True, False], observed
    for name in ("unknown_wildcard", "unreviewed_prefix", "wildcard_publication", "duplicate_publication",
                 "duplicate_json_key", "outside_workspace", "symlink_fixture", "hardlink_fixture",
                 "same_size_tampered_runtime"):
        assert results[name] == {"exit": 2, "report": None}, (name, results[name])
    print(json.dumps({"status": "passed", "version": "2.15.3", "cases": results}, indent=2))


if __name__ == "__main__":
    main()
