"""Run an ephemeral loopback NATS transport only inside the dedicated namespace."""

import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time


SUBJECT = re.compile(r"fixture(?:\.[a-z][a-z0-9_-]{0,23}){1,4}")
WILDCARD = re.compile(r"fixture(?:\.[a-z][a-z0-9_-]{0,23}){0,3}\.\*")
CLIENT_LISTENER = re.compile(rb"Listening for client connections on 127\.0\.0\.1:([0-9]{1,5})\b")
VERSION = "2.15.3"


def distinct_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("repeated fixture key")
    return result


def parse_fixture():
    data = json.loads(Path("/fixture.json").read_text(encoding="utf-8"), object_pairs_hook=distinct_keys)
    if not isinstance(data, dict) or set(data) != {"subscription", "cases"}:
        raise ValueError("expected one subscription and a list of cases")
    subscription, cases = data["subscription"], data["cases"]
    if not isinstance(subscription, str) or not (SUBJECT.fullmatch(subscription) or WILDCARD.fullmatch(subscription)):
        raise ValueError("expected a fixture subscription with exact terms or one terminal wildcard")
    if not isinstance(cases, list) or not 1 <= len(cases) <= 8:
        raise ValueError("expected 1 to 8 synthetic publications")
    seen = set()
    for case in cases:
        if not isinstance(case, dict) or set(case) != {"subject", "delivered"}:
            raise ValueError("expected a publication subject and its delivery expectation")
        subject = case["subject"]
        if not isinstance(subject, str) or not SUBJECT.fullmatch(subject) or subject in seen:
            raise ValueError("expected unique concrete fixture publication subjects")
        if type(case["delivered"]) is not bool:
            raise ValueError("expected a boolean delivery expectation")
        seen.add(subject)
    return subscription, cases


def listener_port(server, log):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        match = CLIENT_LISTENER.search(os.pread(log.fileno(), 16384, 0))
        if match and 1 <= (port := int(match[1])) <= 65535:
            return port
        if server.poll() is not None:
            break
        time.sleep(0.025)
    raise RuntimeError("isolated loopback server did not announce its listener")


def receive_line(reader):
    line = reader.readline(4097)
    if len(line) > 4096 or not line.endswith(b"\r\n"):
        raise RuntimeError("expected one bounded server response")
    return line[:-2]


def exercise(port, subscription, cases):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as stream:
        stream.settimeout(1)
        stream.connect(("127.0.0.1", port))
        with stream.makefile("rb") as reader:
            intro = receive_line(reader)
            if not intro.startswith(b"INFO "):
                raise RuntimeError("expected a NATS INFO greeting")
            info = json.loads(intro[5:])
            if (info.get("version") != VERSION or info.get("host") != "127.0.0.1"
                    or info.get("port") != port or info.get("auth_required") or info.get("tls_required")
                    or info.get("jetstream")):
                raise RuntimeError("server greeting disagrees with the expected ephemeral NATS profile")
            stream.sendall(b'CONNECT {"verbose":false,"pedantic":true,"echo":true}\r\n'
                           + f"SUB {subscription} 1\r\nPING\r\n".encode("ascii"))
            if receive_line(reader) != b"PONG":
                raise RuntimeError("subscription setup was not acknowledged")
            observations = []
            for index, case in enumerate(cases):
                payload = f"fixture-{index}".encode("ascii")
                subject = case["subject"]
                stream.sendall(f"PUB {subject} {len(payload)}\r\n".encode("ascii") + payload + b"\r\nPING\r\n")
                response = receive_line(reader)
                delivered = response.startswith(b"MSG ")
                if delivered:
                    if (response != f"MSG {subject} 1 {len(payload)}".encode("ascii")
                            or reader.read(len(payload) + 2) != payload + b"\r\n"
                            or receive_line(reader) != b"PONG"):
                        raise RuntimeError("delivery did not match the current publication")
                elif response != b"PONG":
                    raise RuntimeError("publication did not finish with a NATS barrier")
                observations.append({"subject": subject, "delivered": delivered,
                                     "matched": delivered == case["delivered"]})
    return observations


def stop_server(server):
    if server.poll() is None:
        server.terminate()
        try:
            server.wait(timeout=1)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=1)


def evaluate(subscription, cases):
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("fixture requires a network namespace with loopback only")
    with tempfile.TemporaryFile() as log:
        server = subprocess.Popen(
            ["/tool/nats-server", "-a", "127.0.0.1", "-p", "-1", "-n", "f1-synthetic-subjects"],
            stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd="/tmp",
        )
        try:
            observations = exercise(listener_port(server, log), subscription, cases)
        finally:
            stop_server(server)
    matched = all(item["matched"] for item in observations)
    return int(not matched), {
        "version": VERSION, "subscription": subscription, "loopback_only": True,
        "matched": matched, "observations": observations,
    }


def main():
    try:
        subscription, cases = parse_fixture()
        status, report = evaluate(subscription, cases)
    except (OSError, RecursionError, RuntimeError, ValueError, subprocess.TimeoutExpired):
        return 2
    print(json.dumps(report, sort_keys=True))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
