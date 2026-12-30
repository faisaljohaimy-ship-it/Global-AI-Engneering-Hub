"""Exercise a synthetic client/server exchange without opening a socket."""

from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import sys


RESPONSES = {1: ("/fixture/alpha", b"alpha"), 3: ("/fixture/beta", b"BETA!")}
EXPECTED_KEYS = {"stream_id", "status", "body_sha256"}


def unique_pairs(pairs):
    output = {}
    for key, value in pairs:
        if key in output:
            raise ValueError("Duplicate stream contract member")
        output[key] = value
    return output


def expected_rows(request):
    if not isinstance(request, dict) or set(request) != {"expected"}:
        raise ValueError("Expected a two-stream HTTP/2 contract")
    expected = request["expected"]
    if not isinstance(expected, list) or len(expected) != 2:
        raise ValueError("Expected exactly two stream verdicts")
    for row in expected:
        if (
            not isinstance(row, dict) or set(row) != EXPECTED_KEYS
            or type(row["stream_id"]) is not int or row["stream_id"] not in RESPONSES
            or type(row["status"]) is not int or not 100 <= row["status"] <= 599
            or not isinstance(row["body_sha256"], str) or len(row["body_sha256"]) != 64
            or any(character not in "0123456789abcdef" for character in row["body_sha256"])
        ):
            raise ValueError("Invalid expected stream row")
    if {row["stream_id"] for row in expected} != RESPONSES.keys():
        raise ValueError("Expected distinct fixed stream identifiers")
    return sorted(expected, key=lambda row: row["stream_id"])


def exchange():
    from h2.config import H2Configuration
    from h2.connection import H2Connection
    from h2.events import DataReceived, RequestReceived, ResponseReceived, StreamEnded

    client = H2Connection(H2Configuration(client_side=True, header_encoding="utf-8"))
    server = H2Connection(H2Configuration(client_side=False, header_encoding="utf-8"))
    client.initiate_connection()
    server.initiate_connection()
    server.receive_data(client.data_to_send())
    client.receive_data(server.data_to_send())
    server.receive_data(client.data_to_send())
    for stream_id, (path, _) in RESPONSES.items():
        client.send_headers(stream_id, [
            (":method", "GET"), (":scheme", "https"), (":authority", "fixture.invalid"), (":path", path),
        ], end_stream=True)
    requests = {event.stream_id: dict(event.headers)[":path"] for event in server.receive_data(client.data_to_send())
                if isinstance(event, RequestReceived)}
    if requests != {stream: path for stream, (path, _) in RESPONSES.items()}:
        raise ValueError("HTTP/2 request stream isolation changed")
    for stream_id in reversed(RESPONSES):
        _, body = RESPONSES[stream_id]
        server.send_headers(stream_id, [(":status", "200"), ("content-type", "text/plain")])
        server.send_data(stream_id, body, end_stream=True)
    status, buffers, done = {}, {stream: bytearray() for stream in RESPONSES}, []
    for event in client.receive_data(server.data_to_send()):
        if isinstance(event, ResponseReceived):
            status[event.stream_id] = int(dict(event.headers)[":status"])
        elif isinstance(event, DataReceived):
            buffers[event.stream_id].extend(event.data)
        elif isinstance(event, StreamEnded):
            done.append(event.stream_id)
    if done != [3, 1] or status.keys() != RESPONSES.keys():
        raise ValueError("HTTP/2 stream completion order changed")
    observed = [
        {"stream_id": stream, "status": status[stream], "body_sha256": sha256(buffers[stream]).hexdigest()}
        for stream in RESPONSES
    ]
    return observed, done


def main():
    sys.path[:0] = [str(Path.cwd() / item) for item in sys.argv[1:]]
    try:
        document = json.loads(Path("request.json").read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)
        expected = expected_rows(document)
        observed, done = exchange()
        matches = expected == observed
        code = 0 if matches else 1
        report = {"status":"matched" if matches else "stream-contract-mismatch","version":version("h2"),
                  "observed":observed,"completion_order":done}
    except (ValueError, RecursionError) as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
