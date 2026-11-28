"""recheck-security-2 item 5: files deleted while kept open count against a run's disk cap.

The per-run disk cap (recheck-security item 3) walked the names below the writable paths. A child that opened files,
unlinked them at once and filled them held 372 MiB past a 256 MiB cap, du showed 1 MiB, and the run ended normally
(SP/work/recheck-security-2/poc/m4_measure_rs2.py ... os unlinked). Each poll now also adds the allocated size of
regular files on the writable paths' filesystems that the launched process or any descendant holds open after their
last name is gone (governor._held_deleted, read from /proc); the run's own captured stdout and stderr are not counted.
"""
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import governor  # noqa: E402

FULL = governor.isolation_probe()["tier"] == "full"
MIB = 1 << 20
# Opens `count` files in the working directory, unlinks each at once, writes `size` MiB into it and keeps it open.
HOLDER = textwrap.dedent('''
    import os, sys, time
    count, size, out_mib = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
    sys.stdout.write("o" * (out_mib << 20)); sys.stdout.flush()
    held = []
    for index in range(count):
        name = "held-%d" % index
        fd = os.open(name, os.O_CREAT | os.O_WRONLY, 0o600)
        os.unlink(name)
        for _ in range(size):
            os.write(fd, b"\\1" * (1 << 20))
        held.append(fd)
    print("HELD", count * size, flush=True)
    time.sleep(float(sys.argv[4]))
''')


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="gaie-sf3d-", dir="/tmp" if os.path.isdir("/tmp") else None)).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = self.tmp / "ws"
        self.work.mkdir(mode=0o700)
        self.device = os.stat(self.work).st_dev

    def launch(self, count, size, *, out_mib=0, sleep=20, disk_mb=8, file_mb=8):
        limits = {"cpu_seconds": 60, "memory_mb": 1024, "file_mb": file_mb, "nofile": 64, "watch": (str(self.work),),
                  "disk_mb": disk_mb}
        started = time.monotonic()
        proc, out, err, limit = governor._launch(
            [os.path.realpath(sys.executable), "-I", "-S", "-c", HOLDER, str(count), str(size), str(out_mib), str(sleep)],
            cwd=str(self.work), env={"PATH": os.defpath, "LANG": "C.UTF-8"}, timeout=60, limits=limits,
            net_in_child=False)
        return limit, governor._text(out), governor._text(err), time.monotonic() - started


class HeldDeletedTests(Case):
    def test_a_deleted_open_file_of_this_process_is_counted_once_and_only_on_the_watched_device(self):
        path = self.work / "gone"
        with open(path, "wb") as handle:
            handle.write(b"\1" * (3 * MIB))
            handle.flush()
            os.fsync(handle.fileno())
            path.unlink()
            twice = os.open(f"/proc/self/fd/{handle.fileno()}", os.O_RDONLY)  # a second descriptor, same inode
            try:
                held = governor._held_deleted(os.getpid(), {self.device})
                self.assertGreaterEqual(held, 3 * MIB)
                self.assertLess(held, 4 * MIB)
                info = os.fstat(handle.fileno())
                self.assertEqual(governor._held_deleted(os.getpid(), {self.device}, {(info.st_dev, info.st_ino)}), 0)
                self.assertEqual(governor._held_deleted(os.getpid(), {self.device + 1}), 0)
            finally:
                os.close(twice)
        self.assertEqual(governor._held_deleted(os.getpid(), {self.device}), 0)  # closed: the space is free again

    def test_descendants_count_and_a_named_file_does_not(self):
        (self.work / "kept").write_bytes(b"\1" * MIB)  # has a name: _disk_usage's part, not this one
        code = ("import os, subprocess, sys, time\n"
                "child = subprocess.Popen([sys.executable, '-I', '-S', '-c', sys.argv[1], '1', '2', '0', '30'],"
                " stdout=subprocess.PIPE)\n"
                "print(child.stdout.readline().decode().strip(), flush=True)\ntime.sleep(30)\n")
        parent = subprocess.Popen([os.path.realpath(sys.executable), "-I", "-S", "-c", code, HOLDER],
                                  cwd=str(self.work), stdout=subprocess.PIPE, start_new_session=True)
        self.addCleanup(parent.stdout.close)
        self.addCleanup(parent.wait)
        self.addCleanup(os.killpg, parent.pid, signal.SIGKILL)  # the child is in the same new process group
        self.assertEqual(parent.stdout.readline().decode().strip(), "HELD 2")
        held = governor._held_deleted(parent.pid, {self.device})
        self.assertGreaterEqual(held, 2 * MIB)
        self.assertLess(held, 3 * MIB)


class CapTests(Case):
    def test_files_deleted_while_kept_open_pass_the_cap_no_longer(self):
        """The reviewer's case, scaled down: 4 x 3 MiB held after unlink against an 8 MiB cap."""
        limit, out, _, elapsed = self.launch(4, 3, sleep=20)
        self.assertEqual(limit, "disk", out)
        self.assertLess(elapsed, 15)  # killed at a poll, not after the sleep

    def test_under_the_cap_the_run_ends_normally(self):
        limit, out, _, _ = self.launch(2, 3, sleep=0.5)
        self.assertIsNone(limit)
        self.assertIn("HELD 6", out)

    def test_the_runs_own_captured_output_is_not_counted(self):
        """6 MiB of stdout (a deleted temporary file the run holds) plus 3 MiB held: 3 MiB against the 8 MiB cap."""
        limit, out, _, _ = self.launch(1, 3, out_mib=6, sleep=0.5)
        self.assertIsNone(limit)
        self.assertIn("HELD 3", out)

    @unittest.skipUnless(FULL, "the strict profile needs the governor's full tier")
    def test_a_strict_sandbox_run_is_killed_at_the_cap(self):
        ran = governor.sandbox_run([os.path.realpath(sys.executable), "-I", "-S", "-c", HOLDER, "4", "3", "0", "20"],
                                   cwd=str(self.work), timeout=60, allowed_paths=[str(self.work)],
                                   require_fs_isolation=True, file_mb=8, disk_mb=8)
        self.assertEqual(ran["limit"], "disk", ran["stdout"] + ran["stderr"])


if __name__ == "__main__":
    unittest.main()
