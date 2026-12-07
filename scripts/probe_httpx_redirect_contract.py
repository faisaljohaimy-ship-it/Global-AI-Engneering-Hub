"""Exercise mock-only HTTPX redirect behavior on fixed synthetic requests."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/httpx-redirect-contract/check.py"
ENTRY = {"method": "POST", "path": "/start"}


def run(workspace, filename="redirect.json"):
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), filename],
        capture_output=True, text=True, check=False, timeout=10,
    )
    return result.returncode, json.loads(result.stdout) if result.stdout else result.stderr


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-httpx-fixture-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        path = workspace / "redirect.json"

        def case(status, location):
            path.write_text(json.dumps({"redirect_status": status, "location": location}), encoding="utf-8")
            return run(workspace)

        good, valid = case(307, "/result")
        if (good != 0 or valid["mock_calls"] != [ENTRY, {"method": "POST", "path": "/result"}]
                or valid["final_status"] != 204 or valid["body_preserved"] is not True):
            raise SystemExit(f"The 307 redirect changed the expected request: {valid}")
        mismatch, wrong = case(303, "/result")
        if (mismatch != 1 or wrong["mock_calls"] != [ENTRY] or wrong["redirect_method"] != "GET"
                or wrong["body_preserved"] is not False or wrong["reason"] != "request-method-or-body-changed"):
            raise SystemExit(f"HTTPX's method-switching 303 redirect was not detected: {wrong}")
        offsite, cross = case(307, "https://different.example.test/result")
        if offsite != 1 or cross["mock_calls"] != [ENTRY] or cross["reason"] != "origin-changed":
            raise SystemExit(f"The cross-origin redirect was not rejected before dispatch: {cross}")
        port, wrong_port = case(307, "https://service.example.test:8443/result")
        if port != 1 or wrong_port["mock_calls"] != [ENTRY] or wrong_port["reason"] != "origin-changed":
            raise SystemExit(f"A different port escaped the origin guard: {wrong_port}")
        path.write_text('{"redirect_status":303,"redirect_status":307,"location":"/result"}', encoding="utf-8")
        duplicate, ambiguous = run(workspace)
        if duplicate != 2 or "Duplicate JSON field" not in ambiguous:
            raise SystemExit(f"An ambiguous duplicate redirect status was accepted: {ambiguous}")
        outside, scope = run(workspace, "../outside.json")
        if outside != 2 or "approved workspace" not in scope:
            raise SystemExit(f"A fixture outside scope was not refused: {scope}")
        print(json.dumps({"status": "passed", "valid": {"exit": good, **valid}, "method_switch": {"exit": mismatch, **wrong},
                          "cross_origin": {"exit": offsite, **cross}, "port_switch": {"exit": port, **wrong_port},
                          "outside_workspace": outside, "duplicate_redirect_status": duplicate,
                          "transport": "MockTransport", "real_network_requests": 0}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
