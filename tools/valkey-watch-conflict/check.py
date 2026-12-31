"""Rehearse fixed optimistic transactions against an isolated local Valkey socket."""

import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
from tempfile import TemporaryDirectory
import time


VERSION = "8.1.1"
SERVER = (3076000, "f61cde9745537a2a55f38c2ff6d062af9e5b6b1a6331934d0c21c3afcbd0b364")
LZF = (14176, "d8289e285ff229271f7b402d71b4cf8021711775d98112abfdce25ae1e3a57a2")
WATCHED = "f1:watched"
RESULT = "f1:result"
FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def reviewed_bytes(filename, pin):
    expected_size, expected_hash = pin
    with os.fdopen(os.open(filename.resolve(strict=True), FLAGS), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != expected_size:
            raise ValueError("runtime artifact does not match the reviewed size")
        data = file.read(expected_size + 1)
    if len(data) != expected_size or sha256(data).hexdigest() != expected_hash:
        raise ValueError("runtime artifact does not match the reviewed digest")
    return data


@contextmanager
def client(address):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(2)
        connection.connect(str(address))
        with connection.makefile("rb") as response:
            def send(*parts):
                encoded = [part.encode("ascii") for part in parts]
                prefix = b"*" + str(len(encoded)).encode() + b"\r\n"
                encoded_parts = b"".join(
                    b"$" + str(len(value)).encode() + b"\r\n" + value + b"\r\n" for value in encoded
                )
                connection.sendall(prefix + encoded_parts)
                line = response.readline(128)
                if line.endswith(b"\r\n"):
                    if line[:1] == b"+":
                        return line[1:-2].decode("ascii")
                    if line in (b"*-1\r\n", b"$-1\r\n"):
                        return None
                    if line == b"*1\r\n" and response.readline(128) == b"+OK\r\n":
                        return ["OK"]
                    if line[:1] == b"$":
                        length = int(line[1:-2])
                        if 0 <= length <= 32:
                            data = response.read(length + 2)
                            if len(data) == length + 2 and data.endswith(b"\r\n"):
                                return data[:-2].decode("ascii")
                raise ValueError("unexpected Valkey reply to a fixed fixture command")

            yield send


def await_socket(address, process):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise ValueError("Valkey exited before opening its private UNIX socket")
        try:
            if stat.S_ISSOCK(address.lstat().st_mode):
                return
        except FileNotFoundError:
            pass
        time.sleep(0.01)
    raise ValueError("Valkey did not open its private UNIX socket")


def verify_socket_boundary(process, address):
    if stat.S_IMODE(address.stat().st_mode) != 0o700:
        raise ValueError("private Valkey socket permissions differ from the fixture contract")
    proc = Path("/proc") / str(process.pid)
    sockets = set()
    for entry in (proc / "fd").iterdir():
        try:
            target = os.readlink(entry)
        except FileNotFoundError:
            continue
        if target.startswith("socket:["):
            sockets.add(target[8:-1])
    for protocol in ("tcp", "tcp6"):
        table = proc / "net" / protocol
        if table.exists():
            rows = [line.split() for line in table.read_text().splitlines()[1:]]
            if any(len(row) > 9 and row[3] == "0A" and row[9] in sockets for row in rows):
                raise ValueError("the fixture opened a TCP listener")


def transaction(address, scenario):
    with client(address) as first, client(address) as second:
        if first("SET", WATCHED, "baseline") != "OK" or first("WATCH", WATCHED) != "OK":
            raise ValueError("could not create the synthetic watched key")
        if scenario == "conflict" and second("SET", WATCHED, "updated") != "OK":
            raise ValueError("could not make the synthetic update")
        if first("MULTI") != "OK" or first("SET", RESULT, "committed") != "QUEUED":
            raise ValueError("could not stage the synthetic transaction")
        decision = first("EXEC")
        if decision not in (None, ["OK"]):
            raise ValueError("unexpected Valkey transaction decision")
        result = second("GET", RESULT)
        watched = second("GET", WATCHED)
    return {
        "actual": "abort" if decision is None else "commit",
        "result_written": result == "committed",
        "concurrent_update_preserved": watched == ("updated" if scenario == "conflict" else "baseline"),
    }


def probe(server, lzf, scenario, expected):
    with TemporaryDirectory(prefix="f1-valkey-") as temp:
        folder = Path(temp)
        executable = folder / "valkey-server"
        executable.write_bytes(reviewed_bytes(server, SERVER))
        executable.chmod(0o500)
        libraries = folder / "lib"
        libraries.mkdir()
        (libraries / "liblzf.so.1").write_bytes(reviewed_bytes(lzf, LZF))
        address = folder / "service.sock"
        command = [
            executable, "--port", "0", "--tls-port", "0", "--unixsocket", address, "--unixsocketperm", "700",
            "--daemonize", "no", "--save", "", "--appendonly", "no", "--protected-mode", "yes",
            "--cluster-enabled", "no", "--enable-module-command", "no", "--enable-debug-command", "no",
            "--maxmemory-clients", "0", "--user", "default", "on", "nopass", "resetkeys", "~f1:*",
            "-@all", "+set", "+get", "+watch", "+multi", "+exec",
        ]
        with subprocess.Popen(
            command, cwd=folder, env={"HOME": temp, "LANG": "C.UTF-8", "LD_LIBRARY_PATH": str(libraries)},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ) as process:
            try:
                await_socket(address, process)
                verify_socket_boundary(process, address)
                result = transaction(address, scenario)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
        if (folder / "dump.rdb").exists() or (folder / "appendonlydir").exists():
            raise ValueError("Valkey wrote an unexpected persistence artifact")

    matches = (result["actual"] == expected and result["result_written"] == (expected == "commit")
               and result["concurrent_update_preserved"])
    return int(not matches), {
        "version": VERSION, "transport": "private-unix-socket", "scenario": scenario,
        "expect": expected, "persistence": False, "tcp_listeners": 0, **result,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", type=Path, required=True)
    parser.add_argument("--liblzf", type=Path, required=True)
    parser.add_argument("--scenario", choices=("isolated", "conflict"), required=True)
    parser.add_argument("--expect", choices=("commit", "abort"), required=True)
    args = parser.parse_args()
    try:
        code, result = probe(args.server, args.liblzf, args.scenario, args.expect)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
