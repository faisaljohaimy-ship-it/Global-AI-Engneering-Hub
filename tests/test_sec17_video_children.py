"""SEC-17: the video pipeline's media children (ffmpeg, ffprobe, the node renderer) receive an exact, allowlisted
environment, never the caller's whole one.

Stand-in programs named node and ffmpeg record the environment they were started with; no real renderer or encoder
runs, so these tests need neither Chromium nor ffmpeg."""

import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

from engineering_os import security_audit, video_pipeline

STUB = """#!{python}
import json, os, pathlib, sys
name = pathlib.Path(sys.argv[0]).name
home = os.environ.get("HOME", "")
pathlib.Path({seen!r}, name + "-" + str(os.getpid()) + ".json").write_text(json.dumps({{
    "env": dict(os.environ), "home_is_dir": os.path.isdir(home),
    "home_mode": os.stat(home).st_mode & 0o777 if os.path.isdir(home) else None}}))
if name == "node":
    job = json.loads(pathlib.Path(sys.argv[3]).read_text("utf-8"))
    result = "result-render.json" if sys.argv[2] == "render" else job["result_path"]
    pathlib.Path(result).write_text(json.dumps({{"frames": []}}))
elif sys.argv[1:] == ["--encode"]:
    sys.stdin.buffer.read()
"""

# Variables a caller may hold that must never reach a media child.
CALLER_ONLY = {"GAIE_SEC17_CALLER_SECRET": "s3cr3t", "LD_PRELOAD": "/nonexistent/sec17-preload.so",
               "NODE_OPTIONS": "--require=/nonexistent/sec17-hook.js", "HTTPS_PROXY": "http://127.0.0.1:9",
               "GIT_DIR": "/nonexistent", "PYTHONPATH": "/nonexistent"}
NODE_ONLY = {"NODE_PATH": "/nonexistent/sec17-node-path", "PLAYWRIGHT_BROWSERS_PATH": "/nonexistent/sec17-browsers"}


class MediaChildEnvironmentTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="gaie-sec17-")
        self.addCleanup(temp.cleanup)
        base = pathlib.Path(temp.name)
        self.bin, self.seen, self.work = base / "bin", base / "seen", base / "work"
        for directory in (self.bin, self.seen, self.work):
            directory.mkdir(mode=0o700)
        for name in ("node", "ffmpeg"):
            (self.bin / name).write_text(STUB.format(python=sys.executable, seen=str(self.seen)), encoding="utf-8")
            os.chmod(self.bin / name, 0o700)
        self.job = self.work / "job.json"
        self.job.write_text(json.dumps({"edition": 1, "result_path": str(self.work / "result.json")}), encoding="utf-8")
        path = os.pathsep.join([str(self.bin), "relative/bin", "", os.environ.get("PATH", os.defpath)])
        patcher = mock.patch.dict(os.environ, {**CALLER_ONLY, **NODE_ONLY, "PATH": path})
        patcher.start()
        self.addCleanup(patcher.stop)

    def records(self):
        rows = {}
        for path in sorted(self.seen.iterdir()):
            name = path.name.split("-", 1)[0]
            rows.setdefault(name, []).append(json.loads(path.read_text("utf-8")))
        return rows

    def run_all_children(self):
        video_pipeline._run([str(self.bin / "ffmpeg")], timeout=60)
        video_pipeline._node(self.work, "probe", self.job, timeout=60)
        video_pipeline._render_frames(self.work, self.job, [str(self.bin / "ffmpeg"), "--encode"], frames=0, timeout=60)

    def test_no_caller_variable_reaches_any_media_child(self):
        self.run_all_children()
        rows = self.records()
        self.assertEqual(len(rows.get("ffmpeg", [])), 2, rows.keys())  # _run and the encoder of _render_frames
        self.assertEqual(len(rows.get("node", [])), 2, rows.keys())  # _node and the renderer of _render_frames
        for name, records in rows.items():
            for record in records:
                env = record["env"]
                for variable in CALLER_ONLY:
                    self.assertNotIn(variable, env, f"{name} received the caller's {variable}")
                allowed = {"PATH", "HOME", "TMPDIR", "LANG", "LC_ALL"} | (set(NODE_ONLY) if name == "node" else set())
                # a Python stand-in may add LC_CTYPE when it coerces the C locale; nothing else is permitted
                self.assertLessEqual(set(env) - {"LC_CTYPE"}, allowed, name)
                self.assertEqual((env["LANG"], env["LC_ALL"]), ("C.UTF-8", "C.UTF-8"))

    def test_only_the_node_renderer_gets_the_playwright_locations(self):
        self.run_all_children()
        rows = self.records()
        for record in rows["node"]:
            for variable, value in NODE_ONLY.items():
                self.assertEqual(record["env"].get(variable), value)
        for record in rows["ffmpeg"]:
            for variable in NODE_ONLY:
                self.assertNotIn(variable, record["env"])

    def test_path_keeps_only_absolute_entries_and_home_is_private_and_removed(self):
        self.run_all_children()
        homes = []
        for records in self.records().values():
            for record in records:
                entries = record["env"]["PATH"].split(os.pathsep)
                self.assertTrue(entries and all(os.path.isabs(entry) for entry in entries), entries)
                self.assertEqual(entries[0], str(self.bin))
                self.assertEqual(record["env"]["HOME"], record["env"]["TMPDIR"])
                self.assertTrue(record["home_is_dir"])
                self.assertEqual(record["home_mode"], 0o700)
                self.assertNotEqual(record["env"]["HOME"], os.path.expanduser("~"))
                homes.append(record["env"]["HOME"])
        self.assertEqual(len(set(homes)), len(homes), "each child has its own private HOME")
        for home in homes:
            self.assertFalse(os.path.exists(home), "the private HOME is removed after the child ends")

    def test_child_env_is_built_from_an_allowlist(self):
        with tempfile.TemporaryDirectory() as private:
            plain = video_pipeline.child_env(private)
            node = video_pipeline.child_env(private, node=True)
        self.assertEqual(set(plain), {"PATH", "HOME", "TMPDIR", "LANG", "LC_ALL"})
        self.assertEqual(set(node), set(plain) | set(NODE_ONLY))

    def test_the_registered_probe_measures_sec17_as_fixed(self):
        with tempfile.TemporaryDirectory(prefix="gaie-sec17-probe-") as base:
            self.assertIs(security_audit.probe_video_children(pathlib.Path(base)), False)


if __name__ == "__main__":
    unittest.main()
