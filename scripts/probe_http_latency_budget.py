"""Verify that equal-status HTTP responses pass or fail a local k6 latency budget."""

import argparse
from functools import partial
from hashlib import file_digest
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import subprocess
import threading
import time


BINARY_SHA256 = "e24c0e749aa5f72ef9bcbf59d137188bb30e0ccd15d7aa4aeac35bda17ce603e"


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/slow":
            time.sleep(0.65)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"synthetic response")

    def log_message(self, *_args):
        pass


def verify_case(binary, script, url, expected_exit):
    run = subprocess.run(
        [binary, "run", "--quiet", "--no-usage-report", script],
        env={"F1_LATENCY_URL": url, "F1_LATENCY_BUDGET_MS": "250"},
        capture_output=True, text=True, timeout=20, check=False,
    )
    if run.returncode != expected_exit:
        raise RuntimeError(f"expected exit {expected_exit}, got {run.returncode}: {run.stderr[-600:]}")
    result = next(json.loads(line) for line in run.stdout.splitlines() if line.startswith('{"budget_ms":'))
    if (result["samples"], result["correct_responses"], result["threshold_passed"]) != (5, 5, expected_exit == 0):
        raise RuntimeError(f"unexpected threshold result: {result}")
    return {"exit": run.returncode, **result}


def probe(binary, script):
    with binary.open("rb") as handle:
        if file_digest(handle, "sha256").hexdigest() != BINARY_SHA256:
            raise ValueError("k6 binary does not match the reviewed Linux x86_64 build")
    version = subprocess.check_output([binary, "version"], env={}, text=True, timeout=5).split()[1]
    with HTTPServer(("127.0.0.1", 0), Fixture) as server:
        server_loop = partial(server.serve_forever, poll_interval=0.05)
        thread = threading.Thread(target=server_loop, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            cases = {
                path: verify_case(binary, script, url + path, expected)
                for path, expected in (("/fast", 0), ("/slow", 99))
            }
        finally:
            server.shutdown()
            thread.join()
    return {"status": "passed", "version": version, "binary_sha256": BINARY_SHA256, "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--script", type=Path, default=Path(__file__).parent.parent / "skills/http-latency-budget-review/latency.js")
    args = parser.parse_args()
    print(json.dumps(probe(args.binary.resolve(strict=True), args.script.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
