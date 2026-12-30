"""Exercise one bounded WebSocket binary message inside a separate loopback namespace."""

import asyncio
import json
import os
import socket
import sys


VERSION = "17.4"
HOST = "127.0.0.1"
INPUT_LIMIT = 2048
SERVER_LIMIT = 32
CLIENT_LIMIT = 64


def reject_noninteger(_):
    raise ValueError("fixture numbers must be integers")


def distinct(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate fixture field")
    return result


def read_fixture(raw):
    if not 1 <= len(raw) <= INPUT_LIMIT:
        raise ValueError("invalid fixture byte size")
    fixture = json.loads(raw.decode("utf-8"), object_pairs_hook=distinct, parse_constant=reject_noninteger,
                         parse_float=reject_noninteger)
    if (not isinstance(fixture, dict) or set(fixture) != {"bytes", "expected"}
            or fixture["expected"] not in ("echo", "oversize") or not isinstance(fixture["bytes"], list)
            or not 1 <= len(fixture["bytes"]) <= CLIENT_LIMIT
            or any(type(value) is not int or not 0 <= value <= 255 for value in fixture["bytes"])):
        raise ValueError("invalid fixture shape or bounds")
    return bytes(fixture["bytes"]), fixture["expected"]


def local_pair(connection):
    return connection.local_address[0] == HOST and connection.remote_address[0] == HOST


async def exercise(payload, serve, connect, closed_error):
    observed = asyncio.get_running_loop().create_future()

    async def echo_one(server_socket):
        if not local_pair(server_socket) or server_socket.request.path != "/":
            await server_socket.close(code=1008)
            return
        try:
            received = await server_socket.recv()
        except closed_error as error:
            if error.sent is not None and error.sent.code == 1009:
                observed.set_result(("oversize", 1009))
            return
        if type(received) is bytes and received == payload:
            await server_socket.send(received)
            observed.set_result(("echo", 1000))

    options = {"compression": None, "ping_interval": None, "close_timeout": 1, "open_timeout": 1.5, "max_queue": 1}
    async with serve(echo_one, HOST, 0, family=socket.AF_INET, max_size=SERVER_LIMIT, **options) as server:
        endpoints = [address.getsockname() for address in server.sockets]
        if len(endpoints) != 1 or endpoints[0][0] != HOST or not 1 <= endpoints[0][1] <= 65535:
            raise RuntimeError("expected one ephemeral IPv4 loopback server endpoint")
        uri = f"ws://{HOST}:{endpoints[0][1]}"
        async with connect(uri, proxy=None, max_size=CLIENT_LIMIT, **options) as client:
            if not local_pair(client):
                raise RuntimeError("WebSocket client did not use the fixed loopback endpoint")
            if client.response.status_code != 101 or "Sec-WebSocket-Extensions" in client.response.headers:
                raise RuntimeError("unexpected upgrade or extension negotiation")
            await client.send(payload)
            try:
                response = await client.recv()
            except closed_error as error:
                if error.rcvd is None or error.rcvd.code != 1009:
                    raise RuntimeError("oversized message did not produce the expected close") from error
                actual = ("oversize", 1009)
            else:
                if type(response) is not bytes or response != payload:
                    raise RuntimeError("binary echo differed from the synthetic payload")
                await client.wait_closed()
                if client.close_code != 1000:
                    raise RuntimeError("binary echo did not close normally")
                actual = ("echo", 1000)
        if await observed != actual:
            raise RuntimeError("server and client outcomes disagreed")
    return actual


def main():
    if (os.readlink("/proc/self/ns/net") == os.environ["F1_WEBSOCKET_PARENT_NETNS"]
            or {name for _, name in socket.if_nameindex()} != {"lo"}):
        return 3
    try:
        payload, expected = read_fixture(sys.stdin.buffer.read(INPUT_LIMIT + 1))
    except (ValueError, RecursionError):
        return 2
    sys.path.insert(0, "/tool/websockets.whl")
    from websockets import __version__
    from websockets.asyncio.client import connect
    from websockets.asyncio.server import serve
    from websockets.exceptions import ConnectionClosedError

    if __version__ != VERSION:
        return 3
    try:
        actual, code = asyncio.run(asyncio.wait_for(exercise(payload, serve, connect, ConnectionClosedError), 5))
    except (OSError, RuntimeError, ConnectionClosedError):
        return 3
    print(json.dumps({"version": VERSION, "expected": expected, "actual": actual, "close_code": code,
                      "payload_bytes": len(payload), "server_limit_bytes": SERVER_LIMIT, "loopback_only": True,
                      "upgrade_status": 101},
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
