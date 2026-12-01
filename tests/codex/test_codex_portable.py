"""Codex installation and optional native, no-model discovery."""
import json
import os
import pathlib
import selectors
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest

from engineering_os import master_docs
from scripts import gaie_bootstrap, gaie_codex_portable, verify_gaie_native_codex


ROOT = pathlib.Path(__file__).resolve().parents[2]
INSTALL = ROOT / "scripts/gaie_codex_portable.py"
SKILLS = set(gaie_bootstrap.pack()["skills"])
CODEX = shutil.which("codex")


class CodexPortableTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="gaie-codex-test-")
        self.addCleanup(temporary.cleanup)
        self.root = pathlib.Path(temporary.name)
        self.home, self.project = self.root / "home", self.root / "project"
        self.home.mkdir(mode=0o700)
        self.project.mkdir(mode=0o700)
        self.env = {
            "PATH": os.environ["PATH"], "LANG": "C.UTF-8", "HOME": str(self.home),
            "CODEX_HOME": str(self.root / "codex"),
            "OPENAI_BASE_URL": "http://127.0.0.1:1/v1",
            "HTTP_PROXY": "http://127.0.0.1:1", "HTTPS_PROXY": "http://127.0.0.1:1",
            "ALL_PROXY": "http://127.0.0.1:1",
        }

    def cli(self, command, *, scope="project", component="skills", write=False, target=None, expected=0, env=None):
        options = ["--scope", scope]
        if component != "skills":
            options.extend(("--component", component))
        if scope == "project":
            options.extend(("--target", str(target or self.project)))
        if write:
            options.append("--apply")
        result = subprocess.run([sys.executable, "-B", str(INSTALL), command, *options],
                                cwd=self.project, env=self.env if env is None else env, text=True,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, expected, result.stderr or result.stdout)
        return json.loads(result.stdout)

    def write_project_fixture(self, path, content=b""):
        for directory in reversed(path.parents):
            if directory.is_relative_to(self.project):
                directory.mkdir(mode=0o700, exist_ok=True)
        path.touch(mode=0o600)
        path.write_bytes(content)

    def test_project_install_verifies_and_rolls_back_without_owning_foreign_files(self):
        root = self.project / ".agents"
        self.assertEqual(set(self.cli("install")["files"].values()), {"would create"})
        self.assertFalse(root.exists())
        foreign = root / "skills/gaie-audit/REFERENCE.md"
        self.write_project_fixture(foreign, (ROOT / "skills/gaie-audit/SKILL.md").read_bytes())
        self.assertEqual(set(self.cli("install", write=True)["files"].values()), {"created", "unchanged"})
        self.assertEqual(set(self.cli("verify")["files"].values()), {"current"})
        self.assertEqual(set(self.cli("install", write=True)["files"].values()), {"unchanged"})
        manifest = json.loads((root / gaie_codex_portable.MANIFEST).read_bytes())
        self.assertNotIn(foreign.relative_to(root).as_posix(), manifest["files"])
        self.assertEqual(set(self.cli("uninstall")["files"].values()), {"would remove"})
        self.assertEqual(set(self.cli("uninstall", write=True)["files"].values()), {"removed"})
        self.assertTrue(foreign.is_file())
        self.assertFalse((root / gaie_codex_portable.MANIFEST).exists())

    def test_unowned_engine_collision_prevents_any_discoverable_install(self):
        root = self.project / ".agents"
        engine = root / gaie_codex_portable.ENGINE / "gaie_router.py"
        self.write_project_fixture(engine, b"# unrelated file\n")
        result = self.cli("install", write=True, expected=1)
        self.assertEqual(result["files"][engine.relative_to(root).as_posix()], "preserved: unowned or locally modified")
        self.assertEqual(list(root.rglob("SKILL.md")), [])
        self.assertEqual(engine.read_text(), "# unrelated file\n")
        self.assertFalse((root / gaie_codex_portable.MANIFEST).exists())

    def test_installed_drift_survives_and_linked_or_shared_directories_are_refused(self):
        root = self.project / ".agents"
        outside = self.root / "outside"
        outside.mkdir()
        root.mkdir(mode=0o700)
        skills = root / "skills"
        skills.symlink_to(outside, target_is_directory=True)
        self.assertEqual(self.cli("install", write=True, expected=1)["status"], "error")
        self.assertEqual(list(outside.iterdir()), [])
        skills.unlink()
        skills.mkdir(mode=0o777)
        skills.chmod(0o777)
        self.assertEqual(self.cli("install", write=True, expected=1)["status"], "error")
        skills.chmod(0o755)
        self.cli("install", write=True)
        edited = skills / "gaie-audit/SKILL.md"
        edited.write_text("local edit")
        self.assertEqual(self.cli("verify", expected=1)["files"][edited.relative_to(root).as_posix()], "modified")
        result = self.cli("uninstall", write=True, expected=1)
        self.assertEqual(result["files"][edited.relative_to(root).as_posix()], "preserved: locally modified")
        self.assertEqual(edited.read_text(), "local edit")

    def test_portable_loader_rejects_drift_and_wrappers_bind_canonical_skills(self):
        self.cli("install", write=True)
        root = self.project / ".agents"
        engine = root / gaie_codex_portable.ENGINE
        portable = subprocess.run([sys.executable, "-B", str(engine / "master_docs.py"), "show", "MASTER_BUILD"],
                                  cwd=self.project, env=self.env, capture_output=True, timeout=10)
        document = master_docs.load_manifest(ROOT)["documents"]["MASTER_BUILD"]
        self.assertEqual(portable.returncode, 0, portable.stderr.decode())
        self.assertEqual(portable.stdout, (ROOT / document["path"]).read_bytes())
        (root / document["installed_as"]["claude"]).write_bytes(b"local edits\n")
        refused = subprocess.run([sys.executable, "-B", str(engine / "master_docs.py"), "show", "MASTER_BUILD"],
                                 cwd=self.project, env=self.env, capture_output=True, timeout=10)
        self.assertNotEqual(refused.returncode, 0)
        projected = gaie_codex_portable.plan()
        wrappers = {relative: content for relative, content in projected.items() if relative.endswith("/SKILL.md")}
        self.assertEqual(set(wrappers), {f"skills/{name}/SKILL.md" for name in SKILLS})
        for relative, wrapper in wrappers.items():
            self.assertIn(gaie_bootstrap.sha((ROOT / relative).read_bytes()).encode(), wrapper)
            reference = relative.replace("/SKILL.md", "/REFERENCE.md")
            self.assertEqual(projected[reference], (ROOT / relative).read_bytes())
        self.assertIn(b"engine/gaie_codex_route.py", wrappers["skills/gaie-master-router/SKILL.md"])
        self.assertIn(b"independently enforced read-only", wrappers["skills/gaie-audit/SKILL.md"])
        for name in sorted(SKILLS):
            with self.subTest(reference=name):
                expected = (ROOT / "skills" / name / "SKILL.md").read_bytes()
                check = subprocess.run(
                    [sys.executable, "-B", str(engine / "gaie_codex_reference.py"), name, gaie_bootstrap.sha(expected)],
                    cwd=self.project, env=self.env, capture_output=True, timeout=10,
                )
                self.assertEqual(check.returncode, 0, check.stderr)
                self.assertEqual(check.stdout, expected)

    def test_portable_codex_routes_with_catalogs_without_claiming_hub_engines(self):
        self.cli("install", write=True)
        engine = self.project / ".agents" / gaie_codex_portable.ENGINE
        for name in ("registry.json", "priority-capability-packs.json"):
            self.assertEqual((engine / name).read_bytes(), (ROOT / "catalog" / name).read_bytes())
        routed = subprocess.run([sys.executable, "-B", str(engine / "gaie_codex_route.py"), "upgrade Sadeed"],
                                cwd=self.project, env=self.env, text=True, capture_output=True, timeout=10)
        self.assertEqual(routed.returncode, 0, routed.stderr or routed.stdout)
        plan = json.loads(routed.stdout)["skill_plan"]
        self.assertTrue(plan["ready"], plan["blockers"])
        deferred = {row["skill"]: row for row in plan["not_applicable"]}
        self.assertFalse(deferred["nextgen-intelligence"]["available"])
        self.assertIn("pinned Hub", deferred["nextgen-intelligence"]["availability_detail"])

    def test_portable_reference_reader_rejects_drift_missing_files_and_symlinks(self):
        self.cli("install", write=True)
        root = self.project / ".agents"
        skill = root / "skills/gaie-audit"
        reference = skill / "REFERENCE.md"
        reader = root / gaie_codex_portable.ENGINE / "gaie_codex_reference.py"
        original = (ROOT / "skills/gaie-audit/SKILL.md").read_bytes()
        digest = gaie_bootstrap.sha(original)
        self.assertIn(f"python3 -B <reader> gaie-audit {digest}".encode(), (skill / "SKILL.md").read_bytes())

        def read():
            return subprocess.run([sys.executable, "-B", str(reader), "gaie-audit", digest],
                                  cwd=self.project, env={**self.env, "PYTHONSAFEPATH": "1"},
                                  capture_output=True, timeout=10)

        before = sorted(root.rglob("*"))
        verified = read()
        self.assertEqual(verified.returncode, 0, verified.stderr.decode())
        self.assertEqual(verified.stdout, original)
        self.assertEqual(sorted(root.rglob("*")), before)

        reference.write_bytes(original + b"\nlocally changed policy\n")
        drifted = read()
        reference.unlink()
        missing = read()
        exact_copy = self.root / "same-reference.md"
        exact_copy.write_bytes(original)
        reference.symlink_to(exact_copy)
        linked = read()
        for result, reason in ((drifted, b"pinned skill digest"), (missing, b"not found"), (linked, b"symlink refused")):
            with self.subTest(reason=reason):
                self.assertEqual(result.returncode, 1, result.stderr.decode())
                self.assertEqual(result.stdout, b"")
                self.assertIn(reason, result.stderr)
        self.assertEqual(exact_copy.read_bytes(), original)

    def test_hub_and_other_hub_checkouts_are_refused(self):
        for marker in ("catalog/packs.json", "engineering_os/master_docs.py", "scripts/gaie_codex_bootstrap.py"):
            path = self.project / marker
            self.write_project_fixture(path)
        for target in (ROOT, self.project):
            with self.subTest(target=target):
                result = self.cli("install", write=True, target=target, expected=1)
                self.assertIn("gaie_codex_bootstrap.py check", result["error"])
        self.assertFalse((self.project / ".agents").exists())

    def test_native_role_files_narrow_features_without_overriding_host_permissions(self):
        expectations = {
            "gaie-specialist.toml": {"apps": False, "plugins": False, "request_permissions_tool": False},
            "gaie-verifier.toml": {
                "apps": False, "plugins": False, "memories": False, "request_permissions_tool": False,
            },
        }
        self.assertEqual(set(gaie_codex_portable.NATIVE_AGENTS), set(expectations))
        for filename, features in expectations.items():
            with self.subTest(filename=filename):
                role = tomllib.loads((ROOT / ".codex/agents" / filename).read_text(encoding="utf-8"))
                self.assertEqual(role["features"], features)
                for setting in ("sandbox_mode", "approval_policy", "network_access",
                                "mcp_servers", "sandbox_workspace_write"):
                    self.assertNotIn(setting, role)

    def test_native_agent_install_preserves_config_and_locally_modified_agents(self):
        codex_home = self.project / ".codex"
        root = codex_home / "agents"
        options = {"component": "native-agents"}
        plan = self.cli("install", **options)
        self.assertEqual(set(plan["files"].values()), {"would create"})
        self.assertFalse(codex_home.exists())
        codex_home.mkdir(mode=0o700)
        config = codex_home / "config.toml"
        config.write_text("# local project configuration\n")
        root.mkdir(mode=0o700)
        foreign = root / "local-role.toml"
        foreign.write_text("# local agent\n")
        self.assertEqual(set(self.cli("install", write=True, **options)["files"].values()), {"created"})
        self.assertEqual(set(self.cli("verify", **options)["files"].values()), {"current"})
        for name in gaie_codex_portable.NATIVE_AGENTS:
            self.assertEqual((root / name).read_bytes(), (ROOT / ".codex/agents" / name).read_bytes())
        edited = root / "gaie-specialist.toml"
        edited.write_text("# local modification\n")
        result = self.cli("uninstall", write=True, expected=1, **options)
        self.assertEqual(result["files"], {
            "gaie-specialist.toml": "preserved: locally modified",
            "gaie-verifier.toml": "removed",
        })
        self.assertEqual(config.read_text(), "# local project configuration\n")
        self.assertEqual(foreign.read_text(), "# local agent\n")
        self.assertEqual(edited.read_text(), "# local modification\n")
        self.assertFalse((self.project / ".agents").exists())

    def test_native_agent_install_refuses_symlinked_codex_directory(self):
        outside = self.root / "outside"
        outside.mkdir()
        (self.project / ".codex").symlink_to(outside, target_is_directory=True)
        result = self.cli("install", component="native-agents", write=True, expected=1)
        self.assertEqual(result["status"], "error")
        self.assertEqual(list(outside.iterdir()), [])

    def test_native_user_agent_install_defaults_to_home_codex_directory(self):
        env = {name: value for name, value in self.env.items() if name != "CODEX_HOME"}
        options = {"scope": "user", "component": "native-agents", "env": env}
        result = self.cli("install", write=True, **options)
        self.assertEqual(pathlib.Path(result["directory"]), self.home / ".codex/agents")
        self.assertEqual(set(self.cli("verify", **options)["files"].values()), {"current"})
        self.assertEqual(set(self.cli("uninstall", write=True, **options)["files"].values()), {"removed"})

    @unittest.skipUnless(CODEX, "Codex CLI is unavailable for native no-model discovery")
    def test_fresh_native_sessions_discover_project_and_user_skills(self):
        for scope, native_scope in (("project", "repo"), ("user", "user")):
            with self.subTest(scope=scope):
                self.cli("install", scope=scope, write=True)
                codex_home = self.root / f"codex-{scope}"
                codex_home.mkdir(mode=0o700)
                env = {**self.env, "CODEX_HOME": str(codex_home)}
                skills = self.discover_native_skills(env, self.project)
                found = {entry["name"]: entry for entry in skills if entry["name"] in SKILLS}
                self.assertEqual(set(found), SKILLS)
                self.assertTrue(all(entry["enabled"] and entry["scope"] == native_scope for entry in found.values()))
                self.cli("uninstall", scope=scope, write=True)

    @unittest.skipUnless(CODEX, "Codex CLI is unavailable for native no-model discovery")
    def test_fresh_native_sessions_discover_project_and_user_agents(self):
        roles = {"gaie_specialist", "gaie_verifier"}
        for scope in ("project", "user"):
            with self.subTest(scope=scope):
                codex_home = self.root / f"codex-agents-{scope}"
                codex_home.mkdir(mode=0o700)
                env = {**self.env, "CODEX_HOME": str(codex_home), "CODEX_NO_UPDATE": "1"}
                (codex_home / "config.toml").write_text(
                    f'[projects.{json.dumps(str(self.project))}]\ntrust_level = "trusted"\n'
                )
                options = {"scope": scope, "component": "native-agents", "env": env}
                self.assertTrue(roles.isdisjoint(self.discover_native_agents(env)))
                result = self.cli("install", write=True, **options)
                native_base = self.project / ".codex" if scope == "project" else codex_home
                self.assertEqual(pathlib.Path(result["directory"]), native_base / "agents")
                self.assertLessEqual(roles, self.discover_native_agents(env))
                self.cli("uninstall", write=True, **options)
                self.assertTrue(roles.isdisjoint(self.discover_native_agents(env)))

    @unittest.skipUnless(CODEX, "Codex CLI is unavailable for native no-model discovery")
    def test_fresh_standalone_project_loads_existing_instructions_with_gaie_capabilities(self):
        instructions = self.project / "AGENTS.md"
        original = b"# Standalone project instructions\nRecord the independent project's acceptance evidence.\n"
        instructions.write_bytes(original)
        codex_home = pathlib.Path(self.env["CODEX_HOME"])
        codex_home.mkdir(mode=0o700)
        (codex_home / "config.toml").write_text(
            f'[projects.{json.dumps(str(self.project))}]\ntrust_level = "trusted"\n'
        )
        env = {**self.env, "CODEX_NO_UPDATE": "1"}
        self.cli("install", write=True)
        self.cli("install", write=True, component="native-agents")
        self.assertEqual(instructions.read_bytes(), original)

        reports = verify_gaie_native_codex.app_server(self.native_command(), self.project, env)
        thread = reports["thread/start"]
        self.assertIn(str(instructions), thread["instructionSources"])
        self.assertTrue(thread["thread"]["ephemeral"])
        self.assertEqual(thread["sandbox"]["type"], "readOnly")
        self.assertFalse(thread["sandbox"]["networkAccess"])
        self.assertEqual(thread["approvalPolicy"], "never")
        entry, = reports["skills/list"]["data"]
        self.assertFalse(entry["errors"])
        found = {
            pathlib.Path(skill["path"]).parent.name for skill in entry["skills"]
            if skill["enabled"] and skill["scope"] == "repo"
            and pathlib.Path(skill["path"]).parent.parent == self.project / ".agents/skills"
        }
        self.assertEqual(found, SKILLS)
        self.assertLessEqual({"gaie_specialist", "gaie_verifier"}, self.discover_native_agents(env))

        self.cli("uninstall", write=True, component="native-agents")
        self.cli("uninstall", write=True)
        self.assertEqual(instructions.read_bytes(), original)

    @staticmethod
    def native_command():
        return [
            CODEX, "--disable", "hooks", "--disable", "remote_plugin", "--disable", "enable_mcp_apps",
            "-c", 'sandbox_mode="read-only"', "-c", 'approval_policy="never"', "-c", "analytics.enabled=false",
        ]

    def discover_native_agents(self, env):
        command = [*self.native_command(), "debug", "prompt-input", "Local GAIE agent discovery."]
        prompt = verify_gaie_native_codex.run_json(command, self.project, env, "Codex native prompt rendering")
        tools = [tool for message in prompt if message.get("role") == "developer" for tool in message.get("tools", [])]
        spawn, = [tool for group in tools for tool in (group, *group.get("tools", []))
                  if tool.get("name") == "spawn_agent"]
        agent_type = spawn["parameters"]["properties"].get("agent_type")
        if agent_type is None:
            return set()
        description = agent_type["description"]
        _, marker, roster = description.partition("Available roles:\n")
        self.assertTrue(marker)
        return {line.removesuffix(": {") for line in roster.splitlines() if line.endswith(": {")}

    def discover_native_skills(self, env, project):
        # This protocol sends no thread, turn, login or model request.
        with subprocess.Popen([CODEX, "app-server", "--listen", "stdio://"], cwd=project, env=env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            entries = [
                {"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "gaie-fixture", "version": "1.0.0"}}},
                {"method": "initialized"},
                {"id": 2, "method": "skills/list", "params": {"cwds": [str(project)], "forceReload": True}},
            ]
            try:
                process.stdin.write(b"".join(json.dumps(entry).encode() + b"\n" for entry in entries))
                process.stdin.flush()
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    deadline, pending = time.monotonic() + 15, b""
                    while time.monotonic() < deadline:
                        if not selector.select(max(0, deadline - time.monotonic())):
                            break
                        chunk = os.read(process.stdout.fileno(), 65536)
                        if not chunk:
                            break
                        lines = (pending + chunk).split(b"\n")
                        pending = lines.pop()
                        for line in lines:
                            entry = json.loads(line)
                            if entry.get("id") == 2:
                                self.assertNotIn("error", entry, entry)
                                return entry["result"]["data"][0]["skills"]
                self.fail("fresh Codex app-server did not return skills/list")
            finally:
                process.stdin.close()
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()


if __name__ == "__main__":
    unittest.main()
