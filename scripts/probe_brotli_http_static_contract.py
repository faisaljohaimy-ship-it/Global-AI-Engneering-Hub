"""Replay bounded HTTP metadata and Brotli bytes for one fixed synthetic asset."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools/brotli-http-static-contract/check.py"


def render(header, encoding="br", budget=2048):
    return json.dumps({
        "accept_encoding": header,
        "expected": {"status": 406 if encoding is None else 200, "encoding": encoding},
        "body_budget": budget,
    }).encode()


def invoke(workspace, fixture, expected):
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(CHECKER), str(workspace), str(fixture)],
        capture_output=True, check=False, timeout=10,
        env={"PATH": "/usr/bin:/bin", "HOME": str(workspace)},
    )
    assert result.returncode == expected, (fixture, result.returncode, result.stderr)
    if expected == 2:
        assert not result.stdout
        assert result.stderr == b"Invalid scoped Brotli HTTP fixture or reviewed runtime unavailable.\n"
        return {"exit": expected, "report": None}
    assert not result.stderr
    report = json.loads(result.stdout)
    headers = report["headers"]
    assert headers["vary"] == "Accept-Encoding"
    assert int(headers["content-length"]) == report["encoded_bytes"]
    if report["encoding"] is None:
        assert report["http_status"] == 406 and report["encoded_bytes"] == 0
        assert report["decoded_sha256"] is None and "content-type" not in headers
    else:
        assert report["http_status"] == 200 and headers["content-type"] == "text/css; charset=utf-8"
        assert report["decoded_sha256"] == report["source_sha256"]
    if report["encoding"] == "br":
        assert headers["content-encoding"] == "br"
        assert report["body_sha256"] != report["source_sha256"]
    else:
        assert "content-encoding" not in headers
    if report["encoding"] == "identity":
        assert report["body_sha256"] == report["source_sha256"]
    return {"exit": expected, "report": report, "stdout_sha256": sha256(result.stdout).hexdigest()}


def main():
    cases = {}
    with TemporaryDirectory(prefix="f1-brotli-") as folder:
        root = Path(folder)
        workspace = root / "fixtures"
        workspace.mkdir()
        (workspace / "nested").mkdir()
        positive = {
            "nested/explicit.json": render("gzip, Br;Q=1.000", budget=256),
            "absent.json": render(None),
            "empty.json": render("", "identity"),
            "whitespace.json": render(" \t", "identity"),
            "explicit-identity-wins.json": render("br;q=0.125, identity; q=0.500", "identity"),
            "br-wins-tie.json": render("identity;q=0.900,br;q=0.900"),
            "wildcard.json": render("gzip;q=1, *;q=0.400"),
            "zero-overrides-wildcard.json": render("br;q=0, *;q=1", "identity"),
            "identity-overrides-zero-wildcard.json": render("*;q=0, identity;q=0.100", "identity"),
            "unknown-coding-falls-back.json": render("gzip, deflate", "identity"),
            "nothing-acceptable.json": render("br;q=0, identity;q=0", None),
            "zero-wildcard.json": render("*;q=0", None),
            "br-overrides-zero-wildcard.json": render("*;q=0, br;q=0.001"),
        }
        negative = {
            "body-budget.json": render("br", budget=1),
            "wrong-representation.json": render("identity", "br"),
            "wrong-status.json": render("br;q=0, identity;q=0", "br"),
        }
        refused = {
            "excessive-quality.json": render("br;q=1.001"),
            "overprecision.json": render("br;q=0.0001"),
            "duplicate-coding.json": render("br, BR;q=0"),
            "extra-parameter.json": render("br; level=5"),
            "newline.json": render("br\r\nX-Test: 1"),
            "non-ascii.json": render("br, ترميز"),
            "non-string.json": render(True),
            "header-too-long.json": render(" " * 129),
            "too-many-codings.json": render("a,b,c,d,e,f,g,h,i"),
            "wrong-budget.json": render("br", budget=True),
            "too-large-budget.json": render("br", budget=8193),
            "extra-input.json": b'{"accept_encoding":"br","expected":{"status":200,"encoding":"br"},"body_budget":800,"asset":"name.css"}',
            "duplicate-json.json": b'{"accept_encoding":"br","accept_encoding":"identity","expected":{"status":200,"encoding":"br"},"body_budget":256}',
            "file-too-large.json": b" " * 1025,
            "supplied.br": b"untrusted asset contents",
        }
        payloads = {**positive, **negative, **refused}
        for name, data in payloads.items():
            (workspace / name).write_bytes(data)
        outside = root / "outside.json"
        outside.write_bytes(render("br"))
        (workspace / "linked-file.json").symlink_to(outside)
        (workspace / "linked-dir").symlink_to(root, target_is_directory=True)
        os.mkfifo(workspace / "pipe.json")
        (workspace / "hardlink.json").hardlink_to(outside)
        before = {name: (workspace / name).read_bytes() for name in payloads}
        for fixture in positive:
            case = invoke(workspace, fixture, 0)
            expect = json.loads(positive[fixture])["expected"]
            assert (case["report"]["http_status"], case["report"]["encoding"]) == (
                expect["status"], expect["encoding"],
            )
            cases[fixture] = case
        assert cases["nested/explicit.json"]["report"]["encoded_bytes"] < cases["empty.json"]["report"]["encoded_bytes"]
        for fixture, mismatch in [
            ("body-budget.json", "body_budget"),
            ("wrong-representation.json", "response"),
            ("wrong-status.json", "response"),
        ]:
            case = invoke(workspace, fixture, 1)
            assert case["report"]["mismatches"] == [mismatch]
            cases[fixture] = case
        for fixture in [
            *refused, "linked-file.json", "linked-dir/outside.json", "pipe.json",
            "hardlink.json", "../outside.json", str(outside),
        ]:
            label = "absolute" if Path(fixture).is_absolute() else fixture
            cases[label] = invoke(workspace, fixture, 2)
        assert cases["nested/explicit.json"] == invoke(workspace, "nested/explicit.json", 0)
        assert before == {name: (workspace / name).read_bytes() for name in payloads}
    print(json.dumps({"status": "passed", "version": "1.2.1", "cases": cases,
                      "inputs_unchanged": True, "repeatable": True}, sort_keys=True))


if __name__ == "__main__":
    main()
