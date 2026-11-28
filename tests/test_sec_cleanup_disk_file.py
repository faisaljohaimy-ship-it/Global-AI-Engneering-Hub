"""sec-cleanup item 7: beside the polled disk cap of a run (sec-fixes-2), RLIMIT_FSIZE holds every file the run
writes to min(file_mb, disk_mb).

Before: the cap was only polled, so one write between two polls could pass it; measured with disk_mb=4 and
file_mb=64, a single 24 MiB write left a 24 MiB file through _launch and 16 MiB through the full-tier
sandbox_run before the kill (SP/work/sec-cleanup/item7-before.txt). Now the write stops at 4 MiB (EFBIG) on every
host; the sum of several files can still pass the cap by what is written between two polls (stated in
governor.py). The _launch tests run on every host (cage limits only); the sandbox_run test needs the full tier.
"""
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import governor  # noqa: E402

MIB = 1 << 20
TIER = governor.isolation_probe()["tier"]
# One write of argv[1] MiB in a single call; prints "wrote" or "refused <errno>".
WRITE = """import sys
try:
    with open("big.bin", "wb") as handle:
        handle.write(b"x" * (int(sys.argv[1]) << 20))
    print("wrote")
except OSError as error:
    print("refused", error.errno)
"""


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(prefix="gaie-scd-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(shutil.rmtree, folder, True)
        self.work = pathlib.Path(os.path.realpath(folder)) / "work"
        self.work.mkdir(mode=0o700)

    def launch(self, size_mb, *, file_mb, disk_mb=None, watch=True):
        limits = {"cpu_seconds": 60, "memory_mb": 1024, "file_mb": file_mb, "nofile": 256}
        if watch:
            limits.update(watch=(str(self.work),), disk_mb=disk_mb)
        env = {"PATH": os.environ.get("PATH", os.defpath), "LANG": "C.UTF-8", "HOME": str(self.work)}
        proc, out, err, limit = governor._launch([sys.executable, "-I", "-S", "-c", WRITE, str(size_mb)],
                                                 cwd=str(self.work), env=env, timeout=60, limits=limits,
                                                 net_in_child=False)
        governor._text(err)
        return proc.returncode, governor._text(out).strip(), limit, self.size()

    def size(self):
        path = self.work / "big.bin"
        return path.stat().st_size if path.exists() else 0


class SingleFileTests(Case):
    def test_one_write_cannot_pass_the_disk_cap(self):
        code, said, limit, size = self.launch(24, file_mb=64, disk_mb=4)
        self.assertEqual((code, said), (0, "refused 27"))  # EFBIG: RLIMIT_FSIZE, not the poll
        self.assertLessEqual(size, 4 * MIB)
        self.assertIsNone(limit)

    def test_a_file_within_the_cap_is_written_whole(self):
        code, said, limit, size = self.launch(3, file_mb=64, disk_mb=4)
        self.assertEqual((code, said, limit, size), (0, "wrote", None, 3 * MIB))

    def test_file_mb_still_bounds_a_file_when_it_is_the_smaller_limit(self):
        code, said, _, size = self.launch(3, file_mb=2, disk_mb=8)
        self.assertEqual(said, "refused 27")
        self.assertLessEqual(size, 2 * MIB)

    def test_a_run_without_writable_paths_keeps_file_mb(self):
        code, said, limit, size = self.launch(6, file_mb=16, watch=False)
        self.assertEqual((code, said, limit, size), (0, "wrote", None, 6 * MIB))


class SandboxRunTests(Case):
    def test_the_full_sandbox_holds_one_file_to_the_disk_cap(self):
        if TIER != "full":
            raise unittest.SkipTest("the full namespace tier is missing here; the _launch tests cover every host")
        run = governor.sandbox_run([sys.executable, "-I", "-S", "-c", WRITE, "24"], cwd=str(self.work), timeout=60,
                                   allowed_paths=[str(self.work)], disk_mb=4)
        self.assertEqual((run["fs_isolated"], run["stdout"].strip()), (True, "refused 27"))
        self.assertLessEqual(self.size(), 4 * MIB)

    def test_the_default_cap_leaves_file_mb_as_the_per_file_limit(self):
        if TIER != "full":
            raise unittest.SkipTest("the full namespace tier is missing here")
        run = governor.sandbox_run([sys.executable, "-I", "-S", "-c", WRITE, "3"], cwd=str(self.work), timeout=60,
                                   allowed_paths=[str(self.work)], file_mb=4)
        self.assertEqual((run["returncode"], run["stdout"].strip(), run["limit"]), (0, "wrote", None))
        self.assertEqual(self.size(), 3 * MIB)


if __name__ == "__main__":
    unittest.main()
