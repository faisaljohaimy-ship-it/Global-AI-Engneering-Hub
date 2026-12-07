"""Verify two interleaved HTTP/2 streams using fixed in-memory payloads."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


PYTHON = "/usr/bin/python3.13"
CHECKER = Path(__file__).resolve().parents[1] / "tools/http2-stream-contract/check.py"
ALPHA = {"stream_id":1, "status":200, "body_sha256":sha256(b"alpha").hexdigest()}
BETA = {"stream_id":3, "status":200, "body_sha256":sha256(b"BETA!").hexdigest()}
EXPECTED = {"expected":[ALPHA,BETA]}


def probe(wheels):
    scores = {}

    def check(name, data, exit_code, directory=wheels):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        child = subprocess.run(
            [PYTHON, "-I", "-B", str(CHECKER), "--wheels", str(directory)],
            input=raw, capture_output=True, timeout=12, check=False,
        )
        report = json.loads(child.stdout)
        assert child.returncode == exit_code, (name, child.returncode, report)
        assert report["status"] == {0:"matched", 1:"stream-contract-mismatch", 2:"refused"}[exit_code]
        if exit_code in (0, 1):
            assert report["version"] == "4.4.1"
            assert report["observed"] == EXPECTED["expected"] and report["completion_order"] == [3, 1]
        scores[name] = {"exit":exit_code, **report}

    check("pair_with_reverse_completion", EXPECTED, 0)
    check("order_independent_expectation", {"expected":[BETA,ALPHA]}, 0)
    check("incorrect_status", {"expected":[{**ALPHA,"status":204},BETA]}, 1)
    check("swapped_stream_bodies", {"expected":[{**ALPHA,"body_sha256":BETA["body_sha256"]},
                                               {**BETA,"body_sha256":ALPHA["body_sha256"]}]}, 1)
    for name, document in (
        ("duplicate_stream", {"expected":[ALPHA,ALPHA]}),
        ("external_target", {**EXPECTED,"authority":"host.example"}),
        ("raw_frame_refused", {**EXPECTED,"frames":"synthetic-should-be-refused"}),
        ("invalid_digest", {"expected":[{**ALPHA,"body_sha256":"-"*64},BETA]}),
        ("wrong_stream_type", {"expected":[{**ALPHA,"stream_id":True},BETA]}),
        ("duplicate_keys", b'{"expected":[],"expected":[]}'),
        ("oversized_contract", b" " * 2049),
    ):
        check(name, document, 2)
    with TemporaryDirectory(prefix="f1-http2-synthetic-") as private:
        stage = Path(private)
        for file in wheels.glob("*.whl"):
            suffix = b"modified" if file.name.startswith("hpack-") else b""
            (stage / file.name).write_bytes(file.read_bytes() + suffix)
        check("tampered_dependency", EXPECTED, 2, stage)
    return {"status":"passed","cases":scores}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheels", type=Path)
    print(json.dumps(probe(parser.parse_args().wheels.resolve(strict=True)), indent=2))
