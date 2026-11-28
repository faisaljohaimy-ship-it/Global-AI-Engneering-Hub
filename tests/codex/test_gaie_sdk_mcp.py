"""Call the vendored SDK over native Codex stdio without a model turn.

Run with GAIE_CHECK_CODEX_SDK=1 in a host sandbox that denies outbound
network access. The project, Git fixture and Codex state are disposable.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import hublink
from scripts.verify_gaie_native_codex import collect, request, run_json


PACK = "pack:engineering-sdk"
TOOLS = {"engineering_discover", "engineering_verify"}


@unittest.skipUnless(os.environ.get("GAIE_CHECK_CODEX_SDK") == "1", "opt in to native Codex SDK acceptance")
class NativeSdkMcpAcceptance(unittest.TestCase):
    def test_independent_project_calls_read_only_sdk_tools(self):
        binary = shutil.which("codex")
        self.assertIsNotNone(binary, "A trusted native Codex CLI is required")
        with tempfile.TemporaryDirectory(prefix="gaie-sdk-native-") as folder:
            lab = Path(folder).resolve()
            source, project, home, codex_state = (lab / name for name in ("hub", "project", "home", "codex"))
            for path in (source, project, home, codex_state):
                path.mkdir(mode=0o700)
            env = {"HOME": str(home), "CODEX_HOME": str(codex_state), "PATH": os.defpath,
                   "LANG": "C.UTF-8", "CODEX_NO_UPDATE": "1", "GIT_CONFIG_NOSYSTEM": "1"}

            self.install_fixture(source, project, env)
            self.configure(project, codex_state)
            before = self.project_bytes(project)
            command = [binary, "--disable", "hooks", "--disable", "remote_plugin",
                       "--disable", "enable_mcp_apps", "-c", 'sandbox_mode="read-only"',
                       "-c", 'approval_policy="never"', "-c", "analytics.enabled=false"]
            config = run_json([*command, "mcp", "list", "--json"], project, env, "SDK config")
            self.assertEqual([(item["name"], item["enabled"]) for item in config], [("engineering", True)])
            self.verify_native_tools(command, project, env)
            self.assertEqual(self.project_bytes(project), before)

    def install_fixture(self, source, project, env):
        def git(cwd, *args):
            subprocess.run(["git", "-C", str(cwd), *args], env=env,
                           check=True, capture_output=True, timeout=20)

        revision = hublink.head()
        files = {row["source"]: row["data"] for row in hublink.resolve(revision, PACK)}
        files["catalog/packs.json"] = hublink.read(revision, "catalog/packs.json")
        for relative, content in files.items():
            destination = source / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)

        # Create a local reviewed-main fixture without changing the actual hub main.
        git(source, "init", "-q", "--template=", "-b", "main")
        git(source, "add", ".")
        git(source, "-c", "user.name=SDK Fixture", "-c", "user.email=fixture@example.invalid",
            "commit", "-qm", "Reviewed SDK fixture")
        git(project, "init", "-q", "--template=")
        with patch.object(hublink, "ROOT", source):
            hublink.register(project, hublink.head(), capabilities=[PACK], apply=True)
            self.assertTrue(hublink.verify(project, strict=True)["ok"])

    @staticmethod
    def configure(project, codex_state):
        (codex_state / "config.toml").write_text(
            f'[projects.{json.dumps(str(project))}]\ntrust_level = "trusted"\n', encoding="utf-8",
        )
        (project / ".codex").mkdir()
        entrypoint = project / ".engineering/sdk/engineering_sdk.py"
        args = json.dumps([str(entrypoint), "mcp", "--project", str(project)])
        (project / ".codex/config.toml").write_text(
            f"[mcp_servers.engineering]\ncommand = {json.dumps(sys.executable)}\nargs = {args}\n"
            "startup_timeout_sec = 10\n", encoding="utf-8",
        )

    @staticmethod
    def project_bytes(project):
        return {path.relative_to(project): path.read_bytes() for path in project.rglob("*")
                if path.is_file() and ".git" not in path.relative_to(project).parts}

    def verify_native_tools(self, command, project, env):
        with subprocess.Popen([*command, "app-server", "--listen", "stdio://"], cwd=project, env=env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            def rpc(seq, method, params):
                process.stdin.write(json.dumps(request(seq, method, params)).encode() + b"\n")
                process.stdin.flush()
                return collect(process, {seq: method})[method]

            try:
                rpc(1, "initialize", {"clientInfo": {"name": "gaie-sdk-acceptance", "version": "1"}})
                process.stdin.write(b'{"jsonrpc":"2.0","method":"initialized"}\n')
                thread = rpc(2, "thread/start", {"cwd": str(project), "ephemeral": True,
                                                "sandbox": "read-only", "approvalPolicy": "never"})
                self.assertTrue(thread["thread"]["ephemeral"])
                self.assertEqual(thread["sandbox"]["type"], "readOnly")
                self.assertFalse(thread["sandbox"]["networkAccess"])
                self.assertEqual(thread["approvalPolicy"], "never")
                thread_id = thread["thread"]["id"]
                status = rpc(3, "mcpServerStatus/list", {"threadId": thread_id, "serverName": "engineering"})
                server, = status["data"]
                self.assertEqual((server["name"], server["runtimeStatus"]), ("engineering", "connected"))
                self.assertEqual(set(server["tools"]), TOOLS)
                self.assertTrue(all(tool["annotations"]["readOnlyHint"] for tool in server["tools"].values()))

                def call(seq, tool, args):
                    return rpc(seq, "mcpServer/tool/call", {
                        "threadId": thread_id, "server": "engineering", "tool": tool, "arguments": args,
                    })

                found = call(4, "engineering_discover", {"query": "spec-kit"})
                self.assertFalse(found["isError"])
                candidates = json.loads(found["content"][0]["text"])
                self.assertIn("github/spec-kit", {entry["id"] for entry in candidates})

                verified = call(5, "engineering_verify", {})
                self.assertFalse(verified["isError"])
                integrity = json.loads(verified["content"][0]["text"])
                self.assertEqual(integrity["status"], "local-integrity-verified")
                self.assertEqual(integrity["sdk_version"], server["serverInfo"]["version"])
                self.assertGreater(integrity["files"], 0)
                self.assertEqual(integrity["network_requests"], 0)
                self.assertTrue(call(6, "engineering_verify", {"write": True})["isError"])
                self.assertTrue(call(7, "deploy", {})["isError"])
            finally:
                process.stdin.close()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()


if __name__ == "__main__":
    unittest.main()
