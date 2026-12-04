"""Run the k6 or OTLP qualification using only an isolated loopback fixture."""

import argparse
import contextlib
import http.server
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid


LOOPBACK = "127.0.0.1"


class Fixture(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        start = time.time_ns()
        status = {"/ok": 200, "/error": 500}.get(self.path, 404)
        if self.server.observer:
            self.server.observer(self.path, status, start)
        self.send_response(status)
        self.end_headers()
        self.wfile.write(str(status).encode())

    def log_message(self, *args):
        pass


@contextlib.contextmanager
def fixture(observer=None):
    with http.server.ThreadingHTTPServer((LOOPBACK, 0), Fixture) as server:
        server.observer = observer
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://{LOOPBACK}:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


K6_SCRIPT = """
import http from 'k6/http';
import { check } from 'k6';
export const options = { vus: 1, iterations: 3, thresholds: { checks: ['rate==1'] } };
export default function () {
    const response = http.get(__ENV.FIXTURE_URL, { redirects: 0, timeout: '3s' });
    check(response, { 'HTTP 200': value => value.status === 200 });
}
export function handleSummary(data) {
    return { stdout: JSON.stringify({
        checks: data.metrics.checks.values,
        threshold: data.metrics.checks.thresholds['rate==1'].ok
    }) + '\\n' };
}
"""


def k6_probe(binary, scratch):
    script = scratch / "threshold.js"
    script.write_text(K6_SCRIPT)
    cases = []
    with fixture() as url:
        for path, expected_exit in (("/ok", 0), ("/error", 99)):
            env = {**os.environ, "FIXTURE_URL": url + path, "K6_NO_USAGE_REPORT": "true"}
            run = subprocess.run([binary, "run", "--quiet", str(script)], env=env,
                                 capture_output=True, text=True, timeout=15)
            if run.returncode != expected_exit:
                raise RuntimeError(f"{path} returned {run.returncode}, expected {expected_exit}: {run.stderr[-600:]}")
            result = next(json.loads(line) for line in run.stdout.splitlines() if line.startswith('{"checks":'))
            checks = result["checks"]
            if checks["passes"] + checks["fails"] != 3 or result["threshold"] != (expected_exit == 0):
                raise RuntimeError(f"unexpected threshold evidence: {result}")
            cases.append({"path": path, "exit": run.returncode, **result})
    return {"status": "passed", "target": "synthetic loopback HTTP", "cases": cases}


def ephemeral_port():
    with socket.socket() as reservation:
        reservation.bind((LOOPBACK, 0))
        return reservation.getsockname()[1]


def get_status(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def collector_probe(binary, scratch):
    port = ephemeral_port()
    config = scratch / "collector.yaml"
    config.write_text(f"""receivers:
  otlp:
    protocols:
      http:
        endpoint: {LOOPBACK}:{port}
exporters:
  debug:
    verbosity: detailed
service:
  pipelines:
    traces:
      receivers: [otlp]
      exporters: [debug]
""")
    observations = {}

    def observe(path, status, start):
        trace = uuid.uuid4().hex
        span = {
            "traceId": trace, "spanId": trace[:16], "name": f"GET {path}", "kind": 2,
            "startTimeUnixNano": str(start), "endTimeUnixNano": str(time.time_ns()),
            "status": {"code": 1 if status == 200 else 2},
            "attributes": [{"key": "http.response.status_code", "value": {"intValue": str(status)}}],
        }
        payload = {"resourceSpans": [{"scopeSpans": [{"spans": [span]}]}]}
        request = urllib.request.Request(f"http://{LOOPBACK}:{port}/v1/traces",
                                         data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=5) as response:
            if response.status != 200:
                raise RuntimeError(f"OTLP receiver returned {response.status}")
        observations[path] = {"status": status, "trace_id": trace}

    logfile = scratch / "collector.log"
    with logfile.open("w") as log:
        process = subprocess.Popen([binary, "--config", str(config)], stdout=log, stderr=log)
        try:
            for attempt in range(60):
                try:
                    with socket.create_connection((LOOPBACK, port), timeout=0.1):
                        break
                except OSError:
                    if process.poll() is not None or attempt == 59:
                        raise RuntimeError(logfile.read_text()[-1500:])
                    time.sleep(0.1)
            with fixture(observe) as url:
                for path, status in (("/ok", 200), ("/error", 500)):
                    if get_status(url + path) != status:
                        raise RuntimeError(f"unexpected service status for {path}")
            for _ in range(30):
                text = logfile.read_text()
                if all(row["trace_id"] in text for row in observations.values()):
                    break
                time.sleep(0.1)
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    spans = re.split(r"Span #\d+", logfile.read_text())
    cases = []
    for path, expected in (("/ok", "ok"), ("/error", "error")):
        row = observations[path]
        matched = [span for span in spans if row["trace_id"] in span]
        if len(matched) != 1 or not re.search(rf"Status code\s*:\s*{expected}\b", matched[0], re.I):
            raise RuntimeError(f"missing exported status {expected} for {path}: {matched}")
        if not re.search(rf"http\.response\.status_code[^\n]*{row['status']}\b", matched[0]):
            raise RuntimeError(f"missing HTTP status attribute for {path}")
        cases.append({"path": path, "http_status": row["status"], "span_status": expected, "trace_id": row["trace_id"]})
    return {"status": "passed", "receiver": "loopback OTLP HTTP", "exporter": "local debug", "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", choices=("k6", "otel"))
    parser.add_argument("binary")
    args = parser.parse_args()
    binary = str(Path(args.binary).resolve(strict=True))
    with tempfile.TemporaryDirectory(prefix="f1-candidate-") as scratch:
        result = {"k6": k6_probe, "otel": collector_probe}[args.probe](binary, Path(scratch))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
