"""Check a synthetic same-origin redirect contract using HTTPX MockTransport only."""

import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import stat


VERSION = "0.29.0"
ORIGIN = "https://service.example.test"
BODY = b"synthetic-request-body"
MAX_BYTES = 4096
REDIRECTS = {301, 302, 303, 307, 308}
LOCATION = re.compile(r"(?:https?://(?:service|different)\.example\.test(?::8443)?)?/[A-Za-z0-9._/-]{1,128}")


def unique_keys(entries):
    result = {}
    for key, value in entries:
        if key in result:
            raise ValueError("Duplicate JSON field in redirect fixture.")
        result[key] = value
    return result


def fixture(workspace, relative):
    path = workspace / relative
    parent = path.parent.resolve(strict=True)
    if relative.is_absolute() or path.suffix != ".json" or not parent.is_relative_to(workspace):
        raise ValueError("Expected a synthetic JSON fixture inside the approved workspace.")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(parent / path.name, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("Expected a regular fixture up to 4 KiB.")
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Fixture exceeded 4 KiB while reading it.")
    obj = json.loads(data, object_pairs_hook=unique_keys)
    if not isinstance(obj, dict) or set(obj) != {"redirect_status", "location"}:
        raise ValueError("Expected redirect_status and a synthetic fixture location.")
    status, location = obj["redirect_status"], obj["location"]
    if type(status) is not int or status not in REDIRECTS or not isinstance(location, str) or not LOCATION.fullmatch(location):
        raise ValueError("Expected a redirect status and path or a URL on the reserved example.test fixtures.")
    if location.startswith("//"):
        raise ValueError("Use a path or explicit reserved fixture origin.")
    return status, location


def verify_runtime():
    requirements = Path(__file__).with_name("requirements.lock").read_text(encoding="utf-8")
    for line in requirements.splitlines():
        name, item = line.split("==", maxsplit=1)
        if version(name) != item.split()[0]:
            raise ValueError("The Python environment differs from the reviewed HTTPX wheel closure.")


def redirect_contract(status, location):
    import httpx

    origin = httpx.URL(ORIGIN)
    calls = []

    def handler(request):
        if (request.url.scheme, request.url.netloc) != (origin.scheme, origin.netloc):
            raise ValueError("A request escaped the synthetic origin.")
        calls.append({"method": request.method, "path": request.url.path})
        if calls[-1] == {"method": "POST", "path": "/start"} and request.content == BODY:
            return httpx.Response(status, headers={"Location": location})
        if calls[-1] == {"method": "POST", "path": "/result"} and request.content == BODY:
            return httpx.Response(204)
        raise ValueError("MockTransport received an unexpected synthetic request.")

    with httpx.Client(transport=httpx.MockTransport(handler), trust_env=False, follow_redirects=False) as client:
        response = client.post(ORIGIN + "/start", content=BODY)
        target = response.next_request
        reason = None
        final_status = None
        body_preserved = None
        if target is None:
            reason = "missing-redirect"
        elif (target.url.scheme, target.url.netloc) != (origin.scheme, origin.netloc):
            reason = "origin-changed"
        elif target.url.path != "/result":
            reason = "target-path-changed"
        else:
            body_preserved = target.read() == BODY
            if target.method != "POST" or not body_preserved:
                reason = "request-method-or-body-changed"
            else:
                final_status = client.send(target, follow_redirects=False).status_code
    return {"matched": reason is None and final_status == 204, "reason": reason, "redirect_status": status,
            "mock_calls": calls, "final_status": final_status, "httpx": VERSION,
            "redirect_method": target.method if target is not None else None, "body_preserved": body_preserved}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        status, location = fixture(args.workspace.resolve(strict=True), args.fixture)
        verify_runtime()
        report = redirect_contract(status, location)
    except (OSError, ValueError, ImportError, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return 0 if report["matched"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
