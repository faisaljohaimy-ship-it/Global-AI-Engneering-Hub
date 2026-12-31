"""The full sandbox on a host whose system directories hold locked submounts (WSL2 mounts four
under /usr). In an unprivileged user+mount namespace the kernel refuses a non-recursive bind of
such a directory (mount(2), EINVAL); the governor then binds that system directory whole and makes
every mount of the tree read-only, nosuid and nodev. A caller's read path or writable path with
locked submounts is still refused. These tests rebuild that condition on any host with user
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

# Runs inside the sandbox: what it sees of /usr and of the submount below it.
INSIDE = r"""
import json, os, sys
usr_dir = sys.argv[1]
r = {"marker": open(os.path.join(usr_dir, "marker.txt")).read()}
for name, path in (("write_sub", os.path.join(usr_dir, "x.txt")), ("write_usr", "/usr/x.txt")):
    try:
        open(path, "w").write("x"); r[name] = "ok"
    except OSError as exc:
        r[name] = exc.errno
r["options"] = {}
for line in open("/proc/self/mountinfo"):
    fields = line.partition(" - ")[0].split()
    if fields[4] in ("/usr", usr_dir):
        r["options"][fields[4]] = sorted(set(fields[5].split(",")) & {"ro", "rw", "nosuid", "nodev"})
print(json.dumps(r))
"""

# Runs in a nested user+mount namespace, where the tmpfs mounted on `usr_dir` (a directory below
# /usr) and the one below the caller's `tree` are locked submounts.
NESTED = r"""
import json, os, subprocess, sys, tempfile
root, tree, work, usr_dir, inside = sys.argv[1:6]
sys.path.insert(0, root)
from engineering_os import governor
out = {}
target = tempfile.mkdtemp(dir=work)
out["plain_bind_refused"] = subprocess.run(
    ["unshare", "--user", "--map-root-user", "--mount", "--propagation", "private", "--",
     "mount", "--bind", "/usr", target], capture_output=True).returncode != 0
out["tier"] = governor.isolation_probe()["tier"]
out["system_mounts_open"] = (governor.isolation_probe()["full_checks"] or {}).get("system_mounts_open")
out["system"] = {}
for profile, strict in (("legacy", False), ("strict", True)):
    workspace = tempfile.mkdtemp(dir=work)
    ran = governor.sandbox_run([sys.executable, "-I", "-S", "-c", inside, usr_dir], cwd=workspace, timeout=30,
                               allowed_paths=[workspace], require_fs_isolation=strict)
    out["system"][profile] = {"returncode": ran["returncode"], "stderr": ran["stderr"][-300:],
                              "seen": json.loads(ran["stdout"]) if ran["returncode"] == 0 else None}

def refused(**kw):  # the legacy profile reaches the bind; a strict one refuses this scope before mounting
    try:
        governor.sandbox_run(["true"], timeout=30, **kw)
        return "ran"
    except governor.GovernorDenied as exc:
        return str(exc)

workspace = tempfile.mkdtemp(dir=work)
out["read_path"] = refused(cwd=workspace, allowed_paths=[workspace], read_paths=[tree])
out["writable"] = refused(cwd=tree, allowed_paths=[tree])
print(json.dumps(out))
"""
USR_CANDIDATES = ("/usr/share/doc", "/usr/local/share", "/usr/src", "/usr/games", "/usr/include")
REFUSAL = "sandbox-setup-failed: governor-sandbox: setup failed at bind paths: Invalid argument"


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
    """A system directory holding a locked submount is bound whole and sealed; a caller's read path
    or writable path with one fails closed."""

    @classmethod
    def setUpClass(cls):
        probe = governor.isolation_probe()
        if probe["tier"] != "full":
            raise unittest.SkipTest(f"expected limitation of this host: no full sandbox (probe: {probe})")
        cls.unshare = shutil.which("unshare", path=governor._cage().ENV["PATH"])
        if not shutil.which("mount", path=governor._cage().ENV["PATH"]):
            raise unittest.SkipTest("mount(8) is not installed")

    def nested(self):
        usr_dir = next((d for d in USR_CANDIDATES if os.path.isdir(d) and not os.path.islink(d)), None)
        if usr_dir is None:
            self.skipTest("no directory below /usr to mount a submount on")
        work = Path(os.path.realpath(tempfile.mkdtemp(prefix="gaie-gov-submount-")))
        self.addCleanup(shutil.rmtree, work, True)
        tree = work / "tree"
        tree.mkdir()
        setup = ('set -e; mount -t tmpfs -o size=1m tree "$1"; mkdir "$1/sub"; mount -t tmpfs -o size=1m sub "$1/sub"; '
                 'mount -t tmpfs -o size=1m usrsub "$7"; echo held > "$7/marker.txt"; '
                 'exec "$2" --user --map-root-user --mount --propagation private -- '
                 '"$3" -I -B -S -c "$4" "$5" "$1" "$6" "$7" "$8"')
        argv = [self.unshare, "--user", "--map-root-user", "--mount", "--propagation", "private", "--",
                "sh", "-c", setup, "sh", str(tree), self.unshare, sys.executable, NESTED, str(ROOT), str(work),
                usr_dir, INSIDE]
        done = subprocess.run(argv, capture_output=True, text=True, timeout=180, env=dict(governor._cage().ENV))
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        return usr_dir, json.loads(done.stdout.strip().splitlines()[-1])

    def test_locked_system_submount_is_sealed_and_other_scopes_fail_closed(self):
        usr_dir, out = self.nested()
        if not out["plain_bind_refused"]:
            self.skipTest("this kernel binds a tree with locked submounts non-recursively")
        self.assertEqual(out["tier"], "full", out)
        self.assertEqual(out["system_mounts_open"], [])
        for profile, ran in out["system"].items():
            with self.subTest(profile=profile):
                self.assertEqual(ran["returncode"], 0, ran["stderr"])
                seen = ran["seen"]
                self.assertEqual(seen["marker"], "held\n")  # the submount is bound with /usr
                self.assertEqual((seen["write_sub"], seen["write_usr"]), (30, 30))  # EROFS on both mounts
                self.assertEqual(set(seen["options"]), {"/usr", usr_dir})
                for at, options in seen["options"].items():
                    self.assertEqual(options, ["nodev", "nosuid", "ro"], at)
        # a caller's read path or writable path is never bound with its submounts
        self.assertEqual((out["read_path"], out["writable"]), (REFUSAL, REFUSAL))


class MaskTests(unittest.TestCase):
    def test_public_mount_table_hides_the_full_kernel_release(self):
        release = os.uname().release
        table = {"mounts": [["/usr/lib/modules/" + release, "/", "overlay", "ro"]], "links": {}, "aliases": {}}
        with mock.patch.object(governor, "sandbox_run", return_value={"returncode": 0, "mounts": table}):
            rows = governor._strict_mount_probe()["mounts"]
        self.assertEqual(rows[0][0], "/usr/lib/modules/<kernel-release>")
        self.assertNotIn(release, json.dumps(rows))


class HostSystemMountTests(unittest.TestCase):
    def test_every_system_mount_is_sealed_on_this_host(self):
        probe = governor.isolation_probe()
        if probe["tier"] != "full":
            self.skipTest(f"no full sandbox here (probe: {probe})")
        self.assertEqual(probe["full_checks"]["system_mounts_open"], [])


if __name__ == "__main__":
    unittest.main()
