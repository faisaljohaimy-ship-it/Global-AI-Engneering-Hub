"""recheck-security-2 item 5: files deleted while kept open count against a run's disk cap.

The per-run disk cap (recheck-security item 3) walked the names below the writable paths. A child that opened files,
unlinked them at once and filled them held 372 MiB past a 256 MiB cap, du showed 1 MiB, and the run ended normally
(SP/work/recheck-security-2/poc/m4_measure_rs2.py ... os unlinked). Each poll now also adds the allocated size of
regular files on the writable paths' filesystems that the launched process or any descendant holds open after their
last name is gone (governor._held_deleted, read from /proc); the run's own captured stdout and stderr are not counted.

recheck-security-3 F2: that scan stats every descriptor and mapping of the run, and the next poll waited 10 x the time
the last poll took, so 300 processes holding 1000 descriptors each stretched the polls and 400 MiB of named files sat
12 s past a 32 MiB cap. The scan now stops at governor.DISK_HELD_ENTRIES entries (a run that holds more is over the
cap) and only the walk of names sets the pace (BudgetTests).

review-f5 F5E-3: without root the cap could still be passed two ways. A run made a directory mode 000 (or readable but
not searchable) and filled it: the walk skipped what it could not read. And a run mapped a file, removed its name and
closed its descriptor: /proc/<pid>/map_files cannot be opened without CAP_SYS_ADMIN, so the mapping's size was never
read. Now an unreadable directory is walked again inside a user namespace whose root is this user (it may read what
this user owns, unchanged), and a run is unmeasurable (killed, limit "disk") when it cannot; a deleted mapping on a
watched filesystem that this process may not size is unmeasurable as well (OwnerTests; on a root host they run in a
child that drops to an unprivileged user, as on a CI runner).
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
import json
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import governor  # noqa: E402

FULL = governor.isolation_probe()["tier"] == "full"


def _nested():
    """True inside a governor full-tier sandbox (layers.verify runs this file there): its pid 1 is _sandbox_init."""
    try:
        with open("/proc/1/cmdline", "rb") as handle:
            return b"_sandbox_init" in handle.read()
    except OSError:
        return False


NESTED = _nested()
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


# Forks `holders` processes that each keep `dups` descriptors of /dev/null (no disk at all), then sleeps.
DESCRIPTOR_HOLDERS = textwrap.dedent('''
    import os, sys, time
    holders, dups = int(sys.argv[1]), int(sys.argv[2])
    null = os.open("/dev/null", os.O_RDONLY)
    for _ in range(holders):
        if os.fork() == 0:
            keep = [os.dup(null) for _ in range(dups)]
            time.sleep(60)
            os._exit(0)
    print("HOLDERS", holders, flush=True)
    time.sleep(float(sys.argv[3]))
''')


class BudgetTests(Case):
    def holders(self, holders, dups, sleep):
        limits = {"cpu_seconds": 60, "memory_mb": 1024, "file_mb": 8, "nofile": 1024, "watch": (str(self.work),),
                  "disk_mb": 64}
        started = time.monotonic()
        proc, out, err, limit = governor._launch(
            [os.path.realpath(sys.executable), "-I", "-S", "-c", DESCRIPTOR_HOLDERS, str(holders), str(dups), str(sleep)],
            cwd=str(self.work), env={"PATH": os.defpath, "LANG": "C.UTF-8"}, timeout=60, limits=limits,
            net_in_child=False)
        return limit, governor._text(out) + governor._text(err), time.monotonic() - started

    def test_a_run_holding_more_entries_than_the_budget_cannot_be_measured(self):
        null = [os.open(os.devnull, os.O_RDONLY) for _ in range(64)]
        try:
            self.assertEqual(governor._held_deleted(os.getpid(), {self.device}), 0)
            self.assertIsNone(governor._held_deleted(os.getpid(), {self.device}, budget=32))
        finally:
            for fd in null:
                os.close(fd)

    def test_the_run_tree_is_read_from_the_runs_own_children(self):
        parent = subprocess.Popen([os.path.realpath(sys.executable), "-I", "-S", "-c", DESCRIPTOR_HOLDERS, "3", "1", "30"],
                                  stdout=subprocess.PIPE, start_new_session=True)
        self.addCleanup(parent.stdout.close)
        self.addCleanup(parent.wait)
        self.addCleanup(os.killpg, parent.pid, signal.SIGKILL)
        self.assertEqual(parent.stdout.readline().decode().strip(), "HOLDERS 3")
        tree = governor._run_tree(parent.pid, lambda count: True)
        self.assertEqual(tree[0], parent.pid)
        self.assertEqual(len(tree), 4)
        self.assertIsNone(governor._run_tree(parent.pid, lambda count: False))

    def test_three_hundred_descriptor_holders_are_over_the_cap_at_once(self):
        """The reviewer's case: 300 processes x 120 descriptors (36000 entries) against 32768; no disk is used."""
        self.assertLess(32768, 300 * 120)
        self.assertEqual(governor.DISK_HELD_ENTRIES, 32768)
        if NESTED:
            self.skipTest("inside a governor sandbox the outer run's own scan stops it first (the scaled case runs)")
        limit, out, elapsed = self.holders(300, 120, 30)
        self.assertEqual(limit, "disk", out)
        self.assertLess(elapsed, 25)  # killed at a poll, not at the end of its 30 s sleep

    def test_holders_past_a_smaller_budget_are_over_the_cap_at_once(self):
        """The same case scaled down (40 x 60 = 2400 entries against 2000), small enough to run nested too."""
        with mock.patch.object(governor, "DISK_HELD_ENTRIES", 2000):
            limit, out, elapsed = self.holders(40, 60, 30)
        self.assertEqual(limit, "disk", out)
        self.assertLess(elapsed, 25)

    def test_holders_under_the_budget_run_normally(self):
        limit, out, _ = self.holders(20, 20, 0.5)
        self.assertIsNone(limit, out)
        self.assertIn("HOLDERS 20", out)

    def test_a_slow_descriptor_scan_does_not_stretch_the_polls(self):
        """A scan that takes 0.2 s used to push the next poll 2 s away; now the walk of names alone sets the pace."""
        calls, real = [], governor._held_deleted

        def slow(*args, **kwargs):
            calls.append(1)
            time.sleep(0.2)
            return real(*args, **kwargs)
        with mock.patch.object(governor, "_held_deleted", slow):
            limit, out, _ = self.holders(1, 1, 4)
        self.assertIsNone(limit, out)
        self.assertGreaterEqual(len(calls), 6)  # about 16 at this pace; 3 when the scan set it (measured)


NOBODY = 65534
# Writes `size` MiB into each of `count` files under ./hidden, then makes ./hidden mode `mode` (octal) and sleeps.
HIDER = textwrap.dedent('''
    import os, sys, time
    count, size, mode = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3], 8)
    os.mkdir("hidden")
    for index in range(count):
        with open("hidden/f-%d" % index, "wb") as handle:
            for _ in range(size):
                handle.write(b"\\1" * (1 << 20))
    os.chmod("hidden", mode)
    print("HIDDEN", count * size, flush=True)
    time.sleep(float(sys.argv[4]))
''')
# mmap(2) itself: Python's mmap.mmap keeps a duplicate descriptor, which /proc/<pid>/fd would show.
MAP = textwrap.dedent('''
    import ctypes
    def map_page(fd):
        libc = ctypes.CDLL(None, use_errno=True)
        libc.mmap.restype = ctypes.c_void_p
        libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
        address = libc.mmap(None, 4096, 1, 1, fd, 0)  # PROT_READ, MAP_SHARED
        if address in (None, ctypes.c_void_p(-1).value):
            raise OSError(ctypes.get_errno(), "mmap")
        return address
    def unmap_page(address):
        ctypes.CDLL(None).munmap(ctypes.c_void_p(address), ctypes.c_size_t(4096))
''')
exec(MAP)
# Maps each of `count` files of `size` MiB, removes its name and closes its descriptor, then sleeps.
MAPPER = MAP + textwrap.dedent('''
    import os, sys, time
    count, size = int(sys.argv[1]), int(sys.argv[2])
    kept = []
    for index in range(count):
        name = "mapped-%d" % index
        fd = os.open(name, os.O_CREAT | os.O_RDWR, 0o600)
        for _ in range(size):
            os.write(fd, b"\\1" * (1 << 20))
        kept.append(map_page(fd))
        os.unlink(name)
        os.close(fd)
    print("MAPPED", count * size, flush=True)
    time.sleep(float(sys.argv[3]))
''')


class OwnerTests(unittest.TestCase):
    """What a governor without root measures. On a root host each check runs in a child that drops to `nobody`."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="gaie-sf3o-", dir="/tmp" if os.path.isdir("/tmp") else None)).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dropped = None
        if os.geteuid() == 0:
            try:
                os.chown(self.tmp, NOBODY, NOBODY)
            except OSError as exc:  # root of a user namespace where nobody is not mapped (layers.verify)
                self.dropped = f"cannot hand a directory to an unprivileged user here: {exc}"
        governor._cage()  # loaded before any privilege drop (the child may not read the repository)

    def as_user(self, check):
        """check() as this user when it is not root, else in a forked child as `nobody`; its JSON result."""
        if os.geteuid() != 0:
            return json.loads(json.dumps(check()))
        if self.dropped:
            self.skipTest(self.dropped)
        read, write = os.pipe()
        pid = os.fork()
        if pid == 0:  # pragma: no cover - the child
            try:
                os.close(read)
                try:
                    os.setgroups([])
                    os.setresgid(NOBODY, NOBODY, NOBODY)
                    os.setresuid(NOBODY, NOBODY, NOBODY)
                except OSError as exc:  # e.g. root of a user namespace where nobody is not mapped
                    answer = {"skip": f"cannot become an unprivileged user here: {exc}"}
                else:
                    answer = {"ok": check()}
            except BaseException as exc:  # reported to the parent, never raised in the child
                answer = {"error": f"{type(exc).__name__}: {exc}"}
            os.write(write, json.dumps(answer).encode())
            os._exit(0)
        os.close(write)
        with os.fdopen(read, "rb") as handle:
            data = handle.read()
        os.waitpid(pid, 0)
        answer = json.loads(data)
        self.assertNotIn("error", answer, answer.get("error"))
        if "skip" in answer:
            self.skipTest(answer["skip"])
        return answer["ok"]

    def launch(self, code, *args, disk_mb=8):
        work = self.tmp / "ws"

        def run():
            work.mkdir(mode=0o700)
            limits = {"cpu_seconds": 60, "memory_mb": 1024, "file_mb": 8, "nofile": 64, "watch": (str(work),),
                      "disk_mb": disk_mb}
            started = time.monotonic()
            _, out, err, limit = governor._launch(
                [os.path.realpath(sys.executable), "-I", "-S", "-c", code] + [str(value) for value in args],
                cwd=str(work), env={"PATH": os.defpath, "LANG": "C.UTF-8"}, timeout=60, limits=limits,
                net_in_child=False)
            return [limit, governor._text(out) + governor._text(err), time.monotonic() - started]
        return self.as_user(run)

    def test_a_mode_000_directory_and_an_unsearchable_one_are_still_counted(self):
        top = self.tmp

        def check():
            for name, mode, size in (("closed", 0o000, 3), ("listed", 0o600, 2)):
                folder = top / name / "inner"
                folder.mkdir(parents=True)
                (folder / "data").write_bytes(b"\1" * (size * MIB))
                os.chmod(top / name, mode)
            alone = governor._DISK_WALK_SPACE["walk"]([str(top)], governor.DISK_WALK_ENTRIES)
            return [alone, governor._disk_usage([str(top)])]
        (skipped, denied), counted = self.as_user(check)
        self.assertTrue(denied)
        self.assertLess(skipped, 2 * MIB)  # what the walk alone sees: the evasion
        self.assertGreaterEqual(counted, 5 * MIB)
        self.assertLess(counted, 6 * MIB)

    def test_a_run_that_hides_its_files_in_a_mode_000_directory_is_killed_at_the_cap(self):
        limit, out, elapsed = self.launch(HIDER, 4, 3, "000", 20)
        self.assertEqual(limit, "disk", out)
        self.assertLess(elapsed, 15)

    def test_a_mode_000_directory_under_the_cap_runs_normally(self):
        limit, out, _ = self.launch(HIDER, 1, 3, "000", 1)
        self.assertIsNone(limit, out)
        self.assertIn("HIDDEN 3", out)

    def test_what_cannot_be_read_even_as_owner_is_unmeasurable(self):
        with mock.patch.dict(governor._DISK_WALK_SPACE, walk=lambda paths, limit: (0, True)):
            with mock.patch.object(governor.os, "geteuid", return_value=0):
                self.assertIsNone(governor._disk_usage([str(self.tmp)]))  # root: its permission checks already ran
            with mock.patch.object(governor.os, "geteuid", return_value=1000), \
                    mock.patch.object(governor, "_disk_usage_as_owner", return_value=None):
                self.assertIsNone(governor._disk_usage([str(self.tmp)]))
            with mock.patch.object(governor.os, "geteuid", return_value=1000), \
                    mock.patch.object(governor.shutil, "which", return_value=None):
                self.assertIsNone(governor._disk_usage([str(self.tmp)]))  # no unshare: no namespace

    def test_a_deleted_mapping_whose_size_cannot_be_read_is_unmeasurable(self):
        top = self.tmp

        def check():
            device = os.stat(top).st_dev
            fd = os.open(top / "mapped", os.O_CREAT | os.O_RDWR, 0o600)
            os.write(fd, b"\1" * MIB)
            view = map_page(fd)
            os.unlink(top / "mapped")
            os.close(fd)
            try:
                held = governor._held_deleted(os.getpid(), {device})
                other = governor._held_deleted(os.getpid(), {device + 1})
            finally:
                unmap_page(view)
            return [held, other, governor._held_deleted(os.getpid(), {device})]
        held, other, after = self.as_user(check)
        self.assertIsNone(held)
        self.assertEqual(other, 0)  # another filesystem: not this cap's concern
        self.assertEqual(after, 0)  # unmapped: the space is free again

    def test_a_run_that_maps_and_unlinks_its_files_is_killed_at_the_cap(self):
        limit, out, elapsed = self.launch(MAPPER, 3, 3, 20)
        self.assertEqual(limit, "disk", out)
        self.assertLess(elapsed, 15)

    def test_as_root_a_deleted_mapping_is_counted_by_its_size(self):
        try:
            os.stat(f"/proc/self/map_files/{os.listdir('/proc/self/map_files')[0]}")
        except OSError:
            self.skipTest("this process may not open /proc/<pid>/map_files (not root of the host); covered above")
        fd = os.open(self.tmp / "mapped", os.O_CREAT | os.O_RDWR, 0o600)
        os.write(fd, b"\1" * (2 * MIB))
        os.fsync(fd)
        view = map_page(fd)
        os.unlink(self.tmp / "mapped")
        os.close(fd)
        try:
            held = governor._held_deleted(os.getpid(), {os.stat(self.tmp).st_dev})
        finally:
            unmap_page(view)
        self.assertGreaterEqual(held, 2 * MIB)
        self.assertLess(held, 3 * MIB)


if __name__ == "__main__":
    unittest.main()
