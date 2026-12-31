"""Run the repository's browser MCP checks on a loopback page in Chromium."""

import argparse
import base64
import contextlib
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import re
import threading


ROOT = Path(__file__).resolve().parents[1]
PNG = b"\x89PNG\r\n\x1a\n"
PAGE = b"<title>Probe page</title><h1>Hello from the hub</h1><button>Go</button>"


class SyntheticPage(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *args):
        pass


@contextlib.contextmanager
def localhost_page():
    with ThreadingHTTPServer(("127.0.0.1", 0), SyntheticPage) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


def probe(name, tools, browser, output):
    source = ROOT / "activation/tests/mcp_browser_probe.py"
    spec = importlib.util.spec_from_file_location("browser_probe", source)
    shared = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shared)
    command, calls = shared.plan(name, tools, browser, output)
    checks = {}
    with localhost_page() as url, shared.probe_module().Server(command, timeout=60, cwd=output) as server:
        _, navigate, _, _, _ = calls[0]
        text, rejected = server.call(navigate, {"url": url})
        checks["navigation"] = {"passed": not rejected and url in text}
        devtools = name == "chrome-devtools-mcp"
        page_id = None
        if devtools:
            pages, rejected = server.call("list_pages", {})
            page = re.search(rf"^\s*(\d+):\s*(?:Probe page \()?{re.escape(url)}(?:\)|\s|$)", pages, re.M)
            if rejected or not page:
                raise RuntimeError(f"DevTools did not list the fixture page: {pages[:400]}")
            page_id = int(page.group(1))
        for check, tool, arguments, expected, should_fail in calls[1:]:
            if page_id is not None and "pageId" in arguments:
                arguments = dict(arguments, pageId=page_id)
            if check == "screenshot":
                if devtools:
                    # Inline image uses no additional file access on the MCP server.
                    reply = server.request("tools/call", {"name": tool, "arguments": {"pageId": page_id, "format": "png"}})
                    result = reply.get("result", {})
                    image = next((item["data"] for item in result.get("content", [])
                                  if item.get("type") == "image"), "")
                    data = base64.b64decode(image, validate=True)
                    if data.startswith(PNG):
                        (Path(output) / "probe.png").write_bytes(data)
                else:
                    server.call(tool, arguments)
                    image = Path(output) / "probe.png"
                    data = image.read_bytes() if image.is_file() else b""
                checks[check] = {"passed": data.startswith(PNG), "bytes": len(data),
                                 "sha256": hashlib.sha256(data).hexdigest() if data else None}
            else:
                text, rejected = server.call(tool, arguments)
                checks[check] = {"passed": rejected is should_fail and expected in text}
        reported = server.info
    return {"status": "passed" if all(item["passed"] for item in checks.values()) else "failed",
            "server": reported, "fixture": "synthetic loopback HTTP", "checks": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=("playwright-mcp", "chrome-devtools-mcp"))
    parser.add_argument("tools")
    parser.add_argument("browser")
    parser.add_argument("output")
    args = parser.parse_args()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    if (output / "probe.png").exists():
        parser.error("use a fresh output directory for each execution")
    result = probe(args.server, args.tools, args.browser, str(output))
    print(json.dumps(result, indent=2))
    return int(result["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
