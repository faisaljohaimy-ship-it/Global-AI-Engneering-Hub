"""sec-cleanup item 5 (recheck-isolation-2, item 1 informational note): a program in the hub interpreter's own
bin directory passes the same ownership rule as any other strict cmd[0].

Before: _strict_program mounted the hub interpreter's bin directory first and then treated every program in it as
already visible, so _program_mounts returned before _trusted_source: a world-writable `tool` beside a stand-in hub
interpreter under /tmp was accepted (SP/work/sec-cleanup/item5-before.txt), while governor.sandbox_run's docstring
says such a program is refused unless it is this interpreter. Now only the interpreter file itself is exempt.
The stand-in interpreter is a script under a temporary directory (sys.executable patched); _foreign_writer is
mocked only where a case needs a trusted (root-owned) layout. No program is launched except in the last case,
which runs the real hub interpreter in the strict profile where this host has the full tier.
"""
import os
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import governor  # noqa: E402
from engineering_os.governor import GovernorDenied  # noqa: E402

TIER = governor.isolation_probe()["tier"]


class HubBinProgramTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(prefix="gaie-scg-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(shutil.rmtree, folder, True)
        self.base = pathlib.Path(os.path.realpath(folder))
        self.bin = self.base / "py" / "bin"
        self.bin.mkdir(parents=True)
        for name in ("python3", "tool"):
            (self.bin / name).write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            os.chmod(self.bin / name, 0o755)
        self.hub = mock.patch.object(sys, "executable", str(self.bin / "python3"))

    def resolve(self, program):
        with self.hub:
            return governor._strict_program(program, str(self.bin), str(self.base), governor.SYSTEM_DIRS)

    def test_a_changeable_program_beside_the_hub_interpreter_is_refused(self):
        os.chmod(self.bin / "tool", 0o777)
        with self.assertRaises(GovernorDenied) as caught:
            self.resolve("tool")
        self.assertEqual(caught.exception.reason, "program-not-visible")

    def test_the_same_rule_refuses_it_when_only_its_directory_chain_is_changeable(self):
        # /tmp (sticky, world-writable) is above the stand-in: the rule a program anywhere else would meet
        with self.assertRaises(GovernorDenied) as caught:
            self.resolve("tool")
        self.assertEqual(caught.exception.reason, "program-not-visible")
        with self.assertRaises(GovernorDenied):
            governor._trusted_source(str(self.bin / "tool"))

    def test_the_hub_interpreter_itself_stays_exempt(self):
        real, mounts = self.resolve("python3")
        self.assertEqual(real, str(self.bin / "python3"))
        self.assertIn((str(self.bin), str(self.bin)), mounts)

    def test_a_trusted_program_beside_the_hub_interpreter_is_still_accepted(self):
        _, interpreter_mounts = self.resolve("python3")
        with mock.patch.object(governor, "_foreign_writer", return_value=None):  # a root-owned, unwritable layout
            real, mounts = self.resolve("tool")
        self.assertEqual(real, str(self.bin / "tool"))
        self.assertIn((str(self.bin), str(self.bin)), interpreter_mounts)
        # Python may need its standard library mounted when installed outside the system roots.
        self.assertEqual(mounts, interpreter_mounts)

    def test_a_program_in_a_system_directory_is_unaffected(self):
        shell = os.path.realpath("/bin/sh")
        with self.hub:
            real, _ = governor._strict_program(shell, "/usr/bin:/bin", str(self.base), governor.SYSTEM_DIRS)
        self.assertEqual(real, shell)

    def test_the_real_hub_interpreter_still_runs_strict(self):
        if TIER != "full":
            raise unittest.SkipTest("the full namespace tier is missing on this host")
        work = self.base / "work"
        work.mkdir(mode=0o700)
        run = governor.sandbox_run([sys.executable, "-I", "-S", "-c", "print('ran')"], cwd=str(work), timeout=60,
                                   allowed_paths=[str(work)], require_fs_isolation=True)
        self.assertEqual((run["returncode"], run["stdout"], run["fs_isolated"]), (0, "ran\n", True))


if __name__ == "__main__":
    unittest.main()
