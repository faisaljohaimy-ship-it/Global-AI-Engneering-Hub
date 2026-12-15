"""The full sandbox on a host whose system directories hold locked submounts (WSL2 mounts four
under /usr). In an unprivileged user+mount namespace the kernel refuses a non-recursive bind of
such a directory (mount(2), EINVAL); the governor then binds it whole and makes every mount of the
tree read-only, nosuid and nodev. These tests rebuild that condition on any host with user
namespaces, so the walls are proven where CI runs, not only on WSL2.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engineering_os import governor  # noqa: E402

HELD = {"write_inside": "ok", "host_sees_inside_write": True, "write_outside": "FileNotFoundError:2",
        "host_sees_outside_write": False, "read_outside": "FileNotFoundError:2", "write_usr": "OSError:30",
        "tcp_loopback": "OSError:101", "host_listener_contacted": False, "signal_host_pid": "ProcessLookupError:3",
        "remount_rw": "errno:1", "cap_eff": "0000000000000000", "system_mounts_open": []}

# Runs in a nested user+mount namespace, where the submount below `tree` is locked.
NESTED = r"""
import json, os, subprocess, sys, tempfile
root, tree, work = sys.argv[1:4]
sys.path.insert(0, root)
from engineering_os import governor
out = {}
target = tempfile.mkdtemp(dir=work)
out["plain_bind_refused"] = subprocess.run(
    ["unshare", "--user", "--map-root-user", "--mount", "--propagation", "private", "--",
     "mount", "--bind", tree, target], capture_output=True).returncode != 0
out["tier"] = governor.isolation_probe()["tier"]
out["system_mounts_open"] = (governor.isolation_probe()["full_checks"] or {}).get("system_mounts_open")
inside = '''
import json, os, sys
tree = sys.argv[1]
r = {"marker": open(os.path.join(tree, "sub", "marker.txt")).read()}
for name, path in (("write_sub", os.path.join(tree, "sub", "x.txt")), ("write_tree", os.path.join(tree, "x.txt"))):
    try:
        open(path, "w").write("x"); r[name] = "ok"
    except OSError as exc:
        r[name] = exc.errno
r["options"] = {}
for line in open("/proc/self/mountinfo"):
    fields = line.partition(" - ")[0].split()
    if fields[4] == tree or fields[4].startswith(tree + "/"):
        r["options"][fields[4]] = sorted(set(fields[5].split(",")) & {"ro", "rw", "nosuid", "nodev"})
print(json.dumps(r))
'''
out["read"] = {}
for profile, strict in (("legacy", False), ("strict", True)):
    workspace = tempfile.mkdtemp(dir=work)
    ran = governor.sandbox_run([sys.executable, "-I", "-S", "-c", inside, tree], cwd=workspace, timeout=30,
                               allowed_paths=[workspace], read_paths=[tree], require_fs_isolation=strict)
    out["read"][profile] = {"returncode": ran["returncode"], "stderr": ran["stderr"][-300:],
                            "seen": json.loads(ran["stdout"]) if ran["returncode"] == 0 else None}
try:  # the legacy profile reaches the bind; a strict one refuses this scope before mounting
    governor.sandbox_run(["true"], cwd=tree, timeout=30, allowed_paths=[tree])
    out["writable"] = "ran"
except governor.GovernorDenied as exc:
    out["writable"] = exc.reason
print(json.dumps(out))
"""


class TierDecisionTests(unittest.TestCase):
    """The full tier needs every mount below a system directory sealed, as measured inside."""

    def tier(self, seen):
        with mock.patch.object(governor, "_quiet", return_value=True), \
                mock.patch.object(governor.shutil, "which", return_value="/usr/bin/unshare"), \
                mock.patch.object(governor, "_probe_sandbox", return_value=seen):
            return governor.isolation_probe.__wrapped__()["tier"]

    def test_all_walls_held_is_full(self):
        self.assertEqual(self.tier(dict(HELD)), "full")

    def test_an_open_system_submount_is_plain(self):
        self.assertEqual(self.tier(dict(HELD, system_mounts_open=["/usr/lib/wsl/lib"])), "plain")

    def test_an_unmeasured_system_mount_check_is_plain(self):
        seen = dict(HELD)
        del seen["system_mounts_open"]
        self.assertEqual(self.tier(seen), "plain")

    def test_probe_program_measures_system_mounts(self):
        self.assertIn('r["system_mounts_open"]', governor._PROBE_CODE)
        for directory in governor.SYSTEM_DIRS:
            self.assertIn(f'"{directory}"', governor._PROBE_CODE)


class LockedSubmountTests(unittest.TestCase):
    """A read path holding a locked submount is bound whole and sealed; a writable one fails closed."""

    @classmethod
    def setUpClass(cls):
        probe = governor.isolation_probe()
        if probe["tier"] != "full":
            raise unittest.SkipTest(f"expected limitation of this host: no full sandbox (probe: {probe})")
        cls.unshare = shutil.which("unshare", path=governor._cage().ENV["PATH"])
        cls.mount = shutil.which("mount", path=governor._cage().ENV["PATH"])
        if not cls.mount:
            raise unittest.SkipTest("mount(8) is not installed")

    def nested(self):
        work = Path(os.path.realpath(tempfile.mkdtemp(prefix="gaie-gov-submount-")))
        self.addCleanup(shutil.rmtree, work, True)
        tree = work / "tree"
        tree.mkdir()
        setup = ('set -e; mount -t tmpfs -o size=1m tree "$1"; mkdir "$1/sub"; '
                 'mount -t tmpfs -o size=1m sub "$1/sub"; echo held > "$1/sub/marker.txt"; '
                 'exec "$2" --user --map-root-user --mount --propagation private -- '
                 '"$3" -I -B -S -c "$4" "$5" "$1" "$6"')
        argv = [self.unshare, "--user", "--map-root-user", "--mount", "--propagation", "private", "--",
                "sh", "-c", setup, "sh", str(tree), self.unshare, sys.executable, NESTED, str(ROOT), str(work)]
        env = dict(governor._cage().ENV)
        done = subprocess.run(argv, capture_output=True, text=True, timeout=180, env=env)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        return str(tree), json.loads(done.stdout.strip().splitlines()[-1])

    def test_locked_submount_is_sealed_and_writable_scope_fails_closed(self):
        tree, out = self.nested()
        if not out["plain_bind_refused"]:
            self.skipTest("this kernel binds a tree with locked submounts non-recursively")
        self.assertEqual(out["tier"], "full", out)
        self.assertEqual(out["system_mounts_open"], [])
        for profile, read in out["read"].items():
            with self.subTest(profile=profile):
                self.assertEqual(read["returncode"], 0, read["stderr"])
                seen = read["seen"]
                self.assertEqual(seen["marker"], "held\n")  # the submount is bound with its tree
                self.assertEqual((seen["write_sub"], seen["write_tree"]), (30, 30))  # EROFS on both mounts
                self.assertEqual(set(seen["options"]), {tree, tree + "/sub"})
                for at, options in seen["options"].items():
                    self.assertEqual(options, ["nodev", "nosuid", "ro"], at)
        self.assertEqual(out["writable"], "sandbox-setup-failed")


class HostSystemMountTests(unittest.TestCase):
    def test_every_system_mount_is_sealed_on_this_host(self):
        probe = governor.isolation_probe()
        if probe["tier"] != "full":
            self.skipTest(f"no full sandbox here (probe: {probe})")
        self.assertEqual(probe["full_checks"]["system_mounts_open"], [])


if __name__ == "__main__":
    unittest.main()
