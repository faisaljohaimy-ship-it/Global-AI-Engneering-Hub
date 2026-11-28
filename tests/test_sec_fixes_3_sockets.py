"""review-f5 F5E-1: a run without network could still reach the host through a socket family that a network namespace
does not isolate. On this Firecracker host a loopback run (and a default no-network run) created an AF_VSOCK stream
socket and connected to CID 2, the hypervisor host, which answered (ECONNRESET: something listens there); the same run
could also open NETLINK_SOCK_DIAG and generic netlink sockets.

Every run without network (full tier, loopback or not, and the plain tier) now starts under a socket family filter
(governor._socket_filter, a seccomp program installed before the command starts): only AF_UNIX, AF_INET, AF_INET6 and
NETLINK_ROUTE sockets can be created, any other family fails with EAFNOSUPPORT, io_uring_setup fails with ENOSYS (an
io_uring could create sockets seccomp never sees), and a system call of another architecture ends the process. A
run with network=True is unchanged.
"""
import errno
import os
import pathlib
import shutil
import socket
import struct
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import governor  # noqa: E402

PROBE = governor.isolation_probe()  # measured once, before any test patches it
FULL = PROBE["tier"] == "full"
AF_VSOCK = getattr(socket, "AF_VSOCK", 40)
# Prints one line per socket family: "<name> ok" or "<name> <errno>".
FAMILIES = textwrap.dedent('''
    import ctypes, socket
    def attempt(name, family, kind, protocol=0):
        try:
            socket.socket(family, kind, protocol).close()
            print(name, "ok")
        except OSError as exc:
            print(name, exc.errno)
    attempt("unix", socket.AF_UNIX, socket.SOCK_STREAM)
    attempt("inet", socket.AF_INET, socket.SOCK_STREAM)
    attempt("netlink-route", 16, socket.SOCK_RAW, 0)
    attempt("netlink-diag", 16, socket.SOCK_RAW, 4)
    attempt("netlink-generic", 16, socket.SOCK_RAW, 16)
    attempt("vsock", 40, socket.SOCK_STREAM)
    attempt("packet", 17, socket.SOCK_RAW)
    libc = ctypes.CDLL(None, use_errno=True)
    params = ctypes.create_string_buffer(120)
    result = libc.syscall(425, 4, params)  # io_uring_setup
    print("io_uring", "ok" if result >= 0 else ctypes.get_errno())
    pair = socket.socketpair()
    print("socketpair", "ok" if pair[0].family == socket.AF_UNIX else "unexpected")
''')
DENIED = {"netlink-diag": str(errno.EAFNOSUPPORT), "netlink-generic": str(errno.EAFNOSUPPORT),
          "vsock": str(errno.EAFNOSUPPORT), "packet": str(errno.EAFNOSUPPORT), "io_uring": str(errno.ENOSYS)}
ALLOWED = {"unix": "ok", "inet": "ok", "netlink-route": "ok", "socketpair": "ok"}
# Connects an AF_VSOCK stream socket to CID 2 (the hypervisor host) and prints what happened.
VSOCK_HOST = textwrap.dedent('''
    import socket
    try:
        handle = socket.socket(40, socket.SOCK_STREAM)
    except OSError as exc:
        print("create", exc.errno)
    else:
        handle.settimeout(3)
        try:
            handle.connect((2, 9999))
            print("connected")
        except OSError as exc:
            print("connect", exc.errno)
''')


def parse(text):
    return dict(line.split(" ", 1) for line in text.strip().splitlines() if " " in line)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="gaie-sf3s-", dir="/tmp" if os.path.isdir("/tmp") else None)).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = self.tmp / "ws"
        self.work.mkdir(mode=0o700)

    def run_code(self, code, **options):
        ran = governor.sandbox_run([os.path.realpath(sys.executable), "-I", "-S", "-c", code], cwd=str(self.work),
                                   timeout=60, allowed_paths=[str(self.work)], **options)
        self.assertEqual(ran["returncode"], 0, ran["stdout"] + ran["stderr"])
        return parse(ran["stdout"])


class ProgramTests(unittest.TestCase):
    def test_the_program_is_whole_instructions_with_jumps_inside_it(self):
        program = governor._socket_filter()
        self.assertEqual(len(program) % 8, 0)
        rows = [struct.unpack("=HBBI", program[index:index + 8]) for index in range(0, len(program), 8)]
        self.assertLessEqual(len(rows), 64)
        for index, (code, jt, jf, _) in enumerate(rows):
            if code & 0x07 == 0x05:  # BPF_JMP
                self.assertLess(index + 1 + max(jt, jf), len(rows))
        self.assertEqual(rows[-1][0], 0x06)  # ends with a return

    def test_every_known_machine_has_a_program_and_an_unknown_one_is_refused(self):
        for machine in governor.SOCKET_FILTER_ARCH:
            with self.subTest(machine=machine), mock.patch.object(governor.platform, "machine", return_value=machine):
                self.assertTrue(governor._socket_filter())
        with mock.patch.object(governor.platform, "machine", return_value="vax"):
            with self.assertRaises(governor.GovernorDenied) as caught:
                governor._socket_filter()
        self.assertEqual(caught.exception.reason, "network-isolation-unavailable")

    def test_the_filter_allows_only_the_namespaced_families(self):
        """The filter itself, installed in a child of this process (no namespace at all, so only it denies)."""
        try:
            socket.socket(socket.AF_UNIX).close()
        except PermissionError:
            self.skipTest("socket creation is already denied here (inside a strict sandbox)")
        install = governor._socket_filter_installer()
        read, write = os.pipe()
        pid = os.fork()
        if pid == 0:  # pragma: no cover - the child
            try:
                os.close(read)
                os.dup2(write, 1)
                install()
                exec(compile(FAMILIES, "<families>", "exec"), {})
                sys.stdout.flush()
            finally:
                os._exit(0)
        os.close(write)
        with os.fdopen(read) as handle:
            seen = parse(handle.read())
        os.waitpid(pid, 0)
        for name, expected in {**DENIED, **ALLOWED}.items():
            self.assertEqual(seen.get(name), expected, (name, seen))


class PlainTierTests(Case):
    @unittest.skipUnless(PROBE["root_netns"] or PROBE["userns_netns"], "no network namespace on this host")
    def test_the_plain_tier_without_network_runs_under_the_filter(self):
        with mock.patch.object(governor, "isolation_probe", return_value=dict(PROBE, tier="plain")):
            seen = self.run_code(FAMILIES)
        for name, expected in DENIED.items():
            self.assertEqual(seen.get(name), expected, (name, seen))
        for name, expected in ALLOWED.items():
            self.assertEqual(seen.get(name), expected, (name, seen))


@unittest.skipUnless(FULL, "the governor's full tier is needed")
class FullTierTests(Case):
    def test_loopback_and_default_runs_create_only_the_namespaced_families(self):
        for options in ({"loopback": True}, {}):
            with self.subTest(options=options):
                seen = self.run_code(FAMILIES, **options)
                for name, expected in {**DENIED, **ALLOWED}.items():
                    self.assertEqual(seen.get(name), expected, (name, seen))

    def test_the_hypervisor_host_is_unreachable_over_vsock(self):
        """Measured before the fix on this host: "connect 104" (the host answered). Now the socket cannot be made."""
        for options in ({"loopback": True}, {}):
            with self.subTest(options=options):
                self.assertEqual(self.run_code(VSOCK_HOST, **options), {"create": str(errno.EAFNOSUPPORT)})

    def test_a_loopback_server_and_client_still_work(self):
        code = textwrap.dedent('''
            import socket
            server = socket.create_server(("127.0.0.1", 0))
            client = socket.create_connection(server.getsockname(), timeout=5)
            peer, _ = server.accept()
            client.sendall(b"ping")
            print("loopback", peer.recv(4).decode())
        ''')
        self.assertEqual(self.run_code(code, loopback=True), {"loopback": "ping"})

    def test_a_strict_run_still_denies_every_socket(self):
        seen = self.run_code(FAMILIES, require_fs_isolation=True)
        for name in ("unix", "inet", "netlink-route", "vsock"):
            self.assertEqual(seen.get(name), str(errno.EPERM), (name, seen))

    def test_a_run_with_network_is_not_filtered(self):
        seen = self.run_code(FAMILIES, network=True)
        self.assertEqual(seen.get("netlink-diag"), "ok", seen)
        self.assertEqual(seen.get("io_uring"), "ok", seen)


if __name__ == "__main__":
    unittest.main()
