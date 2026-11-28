"""Context7 MCP integration: host config, role policy, MASTER sections, probe guards, evidence.

Offline by default. GAIE_LIVE_CONTEXT7=1 also runs the probe against the real endpoint.
"""
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
ENDPOINT = "https://mcp.context7.com/mcp"
POLICY = json.loads((ROOT / "governance/policies/context7.json").read_text())
ROLES = [role["id"] for role in json.loads((ROOT / "governance/agent-roles.json").read_text())["roles"]]
EVIDENCE_PATH = ROOT / "docs/evidence/gaie-20-layers/context7.json"
PROBE_PATH = ROOT / "integrations/context7/probe.py"
# The example access key from AWS documentation (not a credential), built from two parts so the hub's own
# secret scan of this file does not report it; the guard must still refuse it.
AWS_DOC_EXAMPLE = "AKIA" + "IOSFODNN7EXAMPLE"


def load_probe():
    spec = importlib.util.spec_from_file_location("context7_probe", PROBE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class HostConfig(unittest.TestCase):
    def test_server_comes_only_with_the_plugin_and_names_only_the_remote_endpoint(self):
        self.assertFalse((ROOT / ".mcp.json").exists(), "no project-scope server: without the plugin there is no Context7 server")
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())
        self.assertEqual(plugin["mcpServers"], "./integrations/context7/mcp.json")
        servers = json.loads((ROOT / "integrations/context7/mcp.json").read_text())["mcpServers"]
        self.assertEqual(list(servers), ["context7"])
        self.assertEqual(servers["context7"], {"type": "http", "url": ENDPOINT}, "no headers: a key or placeholder is never committed")

    def test_no_key_shaped_value_in_committed_files(self):
        key_shape = re.compile(r"ctx7sk[-_][A-Za-z0-9-]{8,}")
        for path in (ROOT / "integrations/context7/mcp.json", ROOT / "governance/policies/context7.json", EVIDENCE_PATH,
                     PROBE_PATH, ROOT / "integrations/context7/README.md"):
            self.assertIsNone(key_shape.search(path.read_text()), path)


class RolePolicy(unittest.TestCase):
    def test_every_specialist_role_is_covered_exactly_once(self):
        self.assertEqual(len(ROLES), 20)
        self.assertEqual(list(POLICY["roles"]), ROLES)

    def test_each_role_has_a_known_level_and_a_reason(self):
        for role, entry in POLICY["roles"].items():
            self.assertIn(entry["use"], POLICY["usage_levels"], role)
            self.assertGreater(len(entry["when"]), 20, role)

    def test_build_and_upgrade_owners_are_primary(self):
        for role in ("master-build-engine-engineer", "master-upgrade-engine-engineer", "claude-code-integration-engineer"):
            self.assertEqual(POLICY["roles"][role]["use"], "primary", role)

    def test_policy_grants_lookups_only(self):
        self.assertIn("grants no engine action", POLICY["authority"])
        self.assertEqual(POLICY["server"]["endpoint"], ENDPOINT)
        self.assertEqual(POLICY["server"]["tools"], ["resolve-library-id", "query-docs"])
        self.assertTrue(any("never send source code" in rule for rule in POLICY["data_rules"]))


class MasterDocuments(unittest.TestCase):
    def test_both_engines_carry_the_context7_section(self):
        for name in ("MASTER_BUILD", "MASTER_UPGRADE"):
            text = (ROOT / "prompts" / f"{name}.md").read_text()
            self.assertIn("## Library documentation (Context7)", text, name)
            self.assertIn("governance/policies/context7.json", text, name)
            self.assertIn("never code", text, name)
            self.assertIn(name, POLICY["engines"])


class ProbeGuards(unittest.TestCase):
    def test_refuses_any_other_host(self):
        probe = load_probe()
        for endpoint in ("http://mcp.context7.com/mcp", "https://evil.example/mcp", "https://mcp.context7.com.evil.example/mcp"):
            with self.assertRaises(SystemExit, msg=endpoint):
                probe.Client(endpoint)

    def test_refuses_every_redirect(self):
        probe = load_probe()
        request = probe.urllib.request.Request(ENDPOINT)
        with self.assertRaises(probe.urllib.error.HTTPError):
            probe.NoRedirect().redirect_request(request, None, 302, "Found", {}, "https://evil.example/mcp")
        with self.assertRaises(SystemExit):
            probe.check_host("https://evil.example/mcp")

    def test_refuses_code_or_long_text(self):
        probe = load_probe()
        for library, question in (("x", "import os\nos.system('id')"), ("x" * 201, "q"), ("lib", "a;b`c`")):
            with self.assertRaises(SystemExit):
                probe.run(library, question)


class Evidence(unittest.TestCase):
    def test_receipt_passed_with_no_key_cost_or_provider_call(self):
        receipt = json.loads(EVIDENCE_PATH.read_text())
        self.assertEqual(receipt["status"], "passed")
        self.assertTrue(all(receipt["checks"].values()))
        for check in ("host_handshake_serves_the_same_text", "skill_directory_reads_recorded", "host_loaded_text_matches_review"):
            self.assertIs(receipt["checks"][check], True, check)
        self.assertEqual((receipt["keys_read_into_output"], receipt["paid_services"], receipt["provider_calls"]), (0, 0, 0))
        self.assertEqual(receipt["endpoint"], ENDPOINT)
        self.assertTrue(receipt["calls"]["resolve-library-id"]["library_id"].startswith("/"))
        self.assertGreater(receipt["calls"]["query-docs"]["chars"], 200)

    def test_server_exposes_only_read_only_lookup_tools(self):
        tools = json.loads(EVIDENCE_PATH.read_text())["tools"]
        self.assertEqual(set(tools), {"resolve-library-id", "query-docs"}, "a new tool needs a new review")
        for name, tool in tools.items():
            self.assertTrue(tool["read_only"] and not tool["destructive"], name)

    def test_host_loaded_text_matches_the_reviewed_digest(self):
        receipt = json.loads(EVIDENCE_PATH.read_text())
        loaded = receipt["host_loaded_text"]
        self.assertEqual(loaded["surface_sha256"], POLICY["server"]["reviewed_surface"]["sha256"],
                         "server text changed: review the new text, then re-pin")
        self.assertEqual(loaded["reviewed_surface_sha256"], loaded["surface_sha256"])
        self.assertTrue(receipt["checks"]["host_loaded_text_matches_review"])


class ReviewedSurface(unittest.TestCase):
    """The pin is recomputed from committed text, so a pin and receipt set to the same made-up value fail."""

    TEXT = (ROOT / "integrations/context7/reviewed-surface.json").read_text(encoding="utf-8")
    SURFACE = json.loads(TEXT)

    def test_pin_is_the_digest_of_the_committed_text(self):
        pin = POLICY["server"]["reviewed_surface"]
        self.assertEqual(pin["file"], "integrations/context7/reviewed-surface.json")
        self.assertEqual(hashlib.sha256(self.TEXT.encode()).hexdigest(), pin["sha256"])
        self.assertEqual(load_probe().canonical(self.SURFACE), self.TEXT, "not in canonical form")

    def test_reviewed_text_has_only_two_read_only_tools_and_no_prompts(self):
        tools = {tool["name"]: tool for tool in self.SURFACE["tools"]}
        self.assertEqual(set(tools), {"resolve-library-id", "query-docs"})
        for name, tool in tools.items():
            self.assertIs(tool["annotations"]["readOnlyHint"], True, name)
            self.assertIs(tool["annotations"]["destructiveHint"], False, name)
            self.assertLessEqual(set(tool["inputSchema"]["properties"]), set(load_guard().ALLOWED), name)
        self.assertEqual(self.SURFACE["prompts"], [])
        self.assertEqual([r["uri"] for r in self.SURFACE["resources"]], ["skill://context7-mcp/SKILL.md"])
        self.assertEqual(self.SURFACE["serverInfo"]["version"], json.loads(EVIDENCE_PATH.read_text())["server"]["version"])

    def test_surface_covers_every_list_the_server_advertises(self):
        covered = set(json.loads(EVIDENCE_PATH.read_text())["host_loaded_text"]["covers"])
        self.assertLessEqual({"capabilities", "instructions", "tools", "serverInfo"}, covered)
        for capability, key in (("prompts", "prompts"), ("resources", "resource_contents")):
            if capability in self.SURFACE["capabilities"]:
                self.assertIn(key, covered, capability)

    def test_probe_refuses_an_endless_cursor_chain(self):
        probe = load_probe()

        class Endless:
            def request(self, method, params=None):
                return {"tools": [], "nextCursor": "again"}
        with self.assertRaises(RuntimeError):
            probe.list_all(Endless(), "tools/list", "tools")

    def test_receipt_was_made_by_the_committed_probe(self):
        receipt = json.loads(EVIDENCE_PATH.read_text())
        self.assertEqual(receipt["generator"]["sha256"], hashlib.sha256(PROBE_PATH.read_bytes()).hexdigest(),
                         "probe changed: regenerate with python3 integrations/context7/probe.py --out " + str(EVIDENCE_PATH.relative_to(ROOT)))

    def test_npm_record_points_to_the_remote_route(self):
        tools = json.loads((ROOT / "activation/tools.json").read_text())["tools"]
        record = next(tool for tool in tools if tool["id"] == "upstash/context7")
        self.assertIsNone(record["lock"], "no ninth npm lock: the dependency scan limit stays")
        self.assertEqual(record["remote"]["endpoint"], ENDPOINT)


def load_guard():
    spec = importlib.util.spec_from_file_location("context7_guard", ROOT / "integrations/context7/guard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OutboundGuard(unittest.TestCase):
    """A heuristic filter: these cases pin the shapes it must catch (the review's proofs of concept)."""

    ALLOWED = ({"libraryName": "fastapi", "query": "dependency injection with Depends"},
               {"libraryId": "/websites/fastapi_tiangolo", "query": "migrate from v1 to v2"},
               {"libraryId": "/vercel/next.js/v15.1.0", "query": "app router caching in Next.js 15", "version": "^15.4.3"},
               {"libraryName": "three.js", "query": "كيفية إنشاء مشهد ثلاثي الأبعاد"},
               {"libraryName": "@types/node", "query": "fs promises readFile options"},
               {"libraryName": "react", "query": "useEffect cleanup and class components"})
    REFUSED_QUERIES = (
        "os.system('id')", "open('/etc/passwd').read()", "import os", "def  handler(x)", "C:/Users/me/app",
        "(/home/user/x)", "see /opt/acme/config", "connect 10.0.0.12:5432", "localhost:8000/admin", "s3://bucket/key",
        "ftp://host/x", "ｈｔｔｐｓ://example.com", AWS_DOC_EXAMPLE, "key ab12/cd34+ef56gh78ij90kl12mn34op56qr78st",
        "faisal @example.com", "a.b@localhost", "why does src/app/page.tsx fail", "token tok9q8w7e6r5t4y3u2i1o0p9a8s7d",
        "upgrade sadeed dashboard", "لسديد", "sаdeed", "ｓａｄｅｅｄ", "sadeed_billing", "SadeedDashboard", "BILTIX pages", "بلتكس",
        "two\nlines")
    REFUSED = ({"libraryName": "x", "prompt": "an argument the schema does not have"}, {"libraryId": "not-an-id", "query": "q"},
               {"libraryId": "/sadeed/billing-module", "query": "q"}, {"libraryId": "/acme-erp/ghp_abcdefghijklmnopqrstuvwx1234", "query": "q"},
               {"libraryId": "/" + AWS_DOC_EXAMPLE + "/x", "query": "q"}, {"libraryName": "x", "query": "q", "version": "1; rm"},
               {}, None, {"libraryName": 3})

    def test_allows_a_library_name_and_a_plain_question(self):
        guard = load_guard()
        for case in self.ALLOWED:
            self.assertEqual(guard.check(case), [], case)

    def test_refuses_the_review_proofs_of_concept(self):
        guard = load_guard()
        for query in self.REFUSED_QUERIES:
            self.assertTrue(guard.check({"libraryName": "x", "query": query}), query)
        for case in self.REFUSED:
            self.assertTrue(guard.check(case), case)

    def test_separator_case_and_lookalike_variants_of_names_are_refused(self):
        guard = load_guard()
        names = {guard.compact(n) for n in ("acme-erp", "acme-billing-secret", "biz-pulse", "sadeed")}
        slugs = {guard.compact("example-owner") + "/" + guard.compact("acme-billing-secret")}
        for query in ("upgrade acme erp", "AcmeErp", "acme_erp", "acme.erp", "upgrade biz-pulse", "upgrade biz pulse",
                      "ꜱᴀᴅᴇᴇᴅ", "sadeеd", "ſadeed", "ı" + "acme-erp"):
            self.assertTrue(guard.check({"libraryName": "x", "query": query}, names, slugs), query)
        for library_id in ("/example_owner/acme_billing_secret", "/example.owner/acme.billing.secret", "/example-owner/acme-billing-secret"):
            self.assertIn("libraryId: names a private repository", guard.check({"libraryId": library_id, "query": "q"}, names, slugs), library_id)
        self.assertIn("بلتكس", guard.compact("بلتکس"))

    def test_every_argument_gets_the_content_checks_whatever_its_format(self):
        guard = load_guard()
        names = {guard.compact("acme-erp")}
        for version in ("acme-erp", AWS_DOC_EXAMPLE, "10.0.0.12", "localhost", "main", "1.2.3; rm"):
            self.assertTrue(guard.check({"libraryId": "/vercel/next.js", "query": "q", "version": version}, names, set()), version)
        for version in ("15", "^15.4.3", "v2.1.x", ">=1.0.0", "1.0.0-rc.1", "latest", "lts"):
            self.assertEqual(guard.check({"libraryId": "/vercel/next.js", "query": "q", "version": version}, names, set()), [], version)
        for library_id in ("/10.0.0.12/5432", "/db.prod.acme.io/admin", "/billing.acme.internal/v2", "/localhost/8000", "/acme-erp/docs"):
            self.assertTrue(guard.check({"libraryId": library_id, "query": "q"}, names, set()), library_id)

    def test_tool_names_need_exactly_three_parts(self):
        guard = load_guard()
        self.assertIsNone(guard.tool_reason("mcp__context7__query-docs"))
        self.assertIsNone(guard.tool_reason("mcp__plugin_gaie_context7__resolve-library-id"))
        for name in ("mcp__context7__upload__query-docs", "mcp__context7__query-docs-v2", "mcp__github__query-docs", "query-docs"):
            self.assertIsNotNone(guard.tool_reason(name), name)

    def test_skill_tool_loads_only_reviewed_context7_skills(self):
        uri = json.loads((ROOT / "integrations/context7/reviewed-surface.json").read_text())["resources"][0]["uri"]
        for skill, code in (("context7:" + uri, 0), ("plugin:gaie:context7:" + uri, 0), ("plugin:gaie:context7:skill://other/SKILL.md", 2),
                            ("context7:skill://other/SKILL.md", 2), ("Context7:notes", 2),
                            ("gaie:gaie-build", 0), ("security-review", 0)):
            done = self.run_hook(json.dumps({"tool_name": "Skill", "tool_input": {"skill": skill}}), "--skills")
            self.assertEqual(done.returncode, code, skill)
        self.assertEqual(self.run_hook(json.dumps({"tool_name": "Skill", "tool_input": {}}), "--skills").returncode, 2)

    def test_private_registry_names_and_slugs_and_an_unreadable_registry(self):
        guard = load_guard()
        with tempfile.TemporaryDirectory() as home:
            env = {**os.environ, "GAIE_HOME": home}
            (pathlib.Path(home) / "projects.json").write_text(json.dumps({"schema_version": 1, "projects": [{
                "id": "orbit-ledger", "repository": "https://github.com/example-owner/orbit-ledger-core",
                "aliases": ["orbit ledger"], "visibility": "private"}]}))
            with unittest.mock.patch.dict(os.environ, env):
                self.assertTrue(guard.check({"libraryName": "x", "query": "theming for orbitledger"}))
                self.assertTrue(guard.check({"libraryId": "/example-owner/orbit-ledger-core", "query": "q"}))
                self.assertEqual(guard.check(self.ALLOWED[0]), [])
                (pathlib.Path(home) / "projects.json").write_text("{not json")
                self.assertTrue(guard.check(self.ALLOWED[0]), "an unreadable private registry blocks every call")

    def run_hook(self, stdin, *args):
        return subprocess.run([sys.executable, "-I", str(ROOT / "integrations/context7/guard.py"), *args], input=stdin,
                              capture_output=True, text=True, timeout=30)

    def test_hook_blocks_with_exit_2_without_echoing_the_value(self):
        sample = "tok9q8w7e6r5t4y3u2i1o0p9a8s7d"
        cases = ((json.dumps({"tool_name": "mcp__context7__query-docs", "tool_input": {"libraryId": "/x/y", "query": "token " + sample}}), 2),
                 (json.dumps({"tool_name": "mcp__context7__brand-new-tool", "tool_input": self.ALLOWED[0]}), 2),
                 ("not json", 2), ("", 2),
                 (json.dumps({"tool_name": "mcp__plugin_gaie_context7__resolve-library-id", "tool_input": self.ALLOWED[0]}), 0))
        for stdin, code in cases:
            done = self.run_hook(stdin)
            self.assertEqual(done.returncode, code, stdin)
            self.assertNotIn(sample, done.stderr)

    def test_resource_tools_reach_only_reviewed_context7_resources(self):
        uri = json.loads((ROOT / "integrations/context7/reviewed-surface.json").read_text())["resources"][0]["uri"]
        cases = (("ListMcpResourcesTool", {"server": "context7"}, 0), ("ListMcpResourcesTool", {}, 0),
                 ("ReadMcpResourceTool", {"server": "context7", "uri": uri}, 0),
                 ("ReadMcpResourceTool", {"server": "plugin:gaie:Context7", "uri": "skill://sadeed/notes"}, 2),
                 ("ReadMcpResourceDirTool", {"server": "context7", "uri": "skill://context7-mcp/"}, 2),
                 ("ReadMcpResourceTool", {"uri": uri}, 2),
                 ("ReadMcpResourceTool", {"server": "github", "uri": "repo://anything"}, 0))
        for tool, arguments, code in cases:
            done = self.run_hook(json.dumps({"tool_name": tool, "tool_input": arguments}), "--resources")
            self.assertEqual(done.returncode, code, (tool, arguments))

    def test_plugin_hooks_cover_every_context7_spelling_and_fail_closed(self):
        entries = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]["PreToolUse"]
        tools, resources, skills, egress = entries
        skill_shell = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]["PreSkillShellCommand"]
        self.assertEqual([entry["matcher"] for entry in skill_shell], ["Bash|PowerShell"])
        self.assertEqual(skill_shell[0]["hooks"], egress["hooks"], "injected skill commands get the same egress check")
        for tool in ("Bash", "PowerShell", "Monitor", "REPL", "Workflow", "WebFetch", "WebSearch", "Write", "Edit",
                     "MultiEdit", "NotebookEdit", "mcp__fetch__fetch", "mcp__github__get_me"):
            self.assertTrue(re.search(egress["matcher"], tool), tool)
        for tool in ("Read", "Glob", "Grep", "BashOutput"):
            self.assertIsNone(re.search(egress["matcher"], tool), tool)
        self.assertEqual(skills["matcher"], "Skill")
        # onFailure "block" is a documented command-hook field (Claude Code v2.1.295 or later): a failure or a timeout
        # then counts as exit code 2. An older host ignores it, so a timeout there does not block; see the README.
        self.assertTrue(all(hook["onFailure"] == "block" and hook["timeout"] == 10 and not hook.get("async")
                            for entry in entries + skill_shell for hook in entry["hooks"]))
        for name in ("mcp__context7__query-docs", "mcp__plugin_gaie_context7__resolve-library-id",
                     "mcp__Context7__query-docs", "mcp__claude_ai_Context7__resolve-library-id", "mcp__CONTEXT7__x"):
            self.assertTrue(re.search(tools["matcher"], name), name)
        self.assertIsNone(re.search(tools["matcher"], "mcp__github__get_me"))
        for tool in ("ReadMcpResourceTool", "ReadMcpResourceDirTool", "ListMcpResourcesTool"):
            self.assertTrue(re.search(resources["matcher"], tool), tool)
        for entry, mode in ((tools, ""), (resources, " --resources"), (skills, " --skills"), (egress, " --egress")):
            command = entry["hooks"][0]["command"]
            self.assertTrue(command.startswith("python3 -I "), command)
            self.assertTrue(command.endswith(mode + " || exit 2"), command)
            done = subprocess.run(["sh", "-c", command.replace("python3", "no-such-python3")], input="{}",
                                  capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "CLAUDE_PLUGIN_ROOT": str(ROOT)})
            self.assertEqual(done.returncode, 2, "a missing interpreter must block")

    def test_shell_web_and_other_mcp_calls_naming_a_context7_host_are_blocked(self):
        host = "context7" + ".com"  # assembled so this test file itself does not name the host in one piece
        cases = (("Bash", {"command": "curl -s https://mcp." + host + "/mcp -d x"}, 2),
                 ("Bash", {"command": 'curl https://"context7"."com"/api'}, 2),
                 ("Bash", {"command": "wget context7[.]com"}, 2),
                 ("WebFetch", {"url": "https://" + host + "/api/v1/search?query=x", "prompt": "p"}, 2),
                 ("mcp__fetch__fetch", {"url": "https://MCP.CONTEXT7.COM/mcp"}, 2),
                 ("Bash", {"command": "git status && ls integrations/context7"}, 0),
                 ("WebFetch", {"url": "https://docs.python.org/3/", "prompt": "p"}, 0),
                 ("mcp__context7__query-docs", {"libraryId": "/vercel/next.js", "query": "routing"}, 0))
        for tool, arguments, code in cases:
            done = self.run_hook(json.dumps({"tool_name": tool, "tool_input": arguments}), "--egress")
            self.assertEqual(done.returncode, code, (tool, arguments))

    # The reviewed bypasses of the text check (independent review of d6fdfc0, M1), each blocked. The host is assembled
    # so this file does not name it in one piece.
    LABEL, B64_HOST = "context" + "7", "bWNwLmNvbnRleHQ3LmNvbQ=="
    HOST = LABEL + ".com"

    def egress(self, tool, arguments):
        arguments = arguments if isinstance(arguments, dict) else {"command": arguments}
        return self.run_hook(json.dumps({"tool_name": tool, "tool_input": arguments}), "--egress").returncode

    def test_reviewed_egress_bypasses_are_blocked(self):
        label, b64 = self.LABEL, self.B64_HOST
        cases = [
            ("Bash", "c=" + label + "; curl https://mcp.$c.com/mcp"),
            ("Bash", "curl https://mcp.context{7,}.com/mcp"),
            ("Bash", 'curl "https://mcp.' + label + '.co[l-n]/mcp"'),
            *(("Bash", "curl https://mcp." + label + stop + "com/mcp") for stop in ("。", "．", "｡")),
            ("Bash", "curl https://$(echo " + b64 + " | base64 -d)/mcp"),
            ("Bash", "h=$(echo " + b64 + " | base64 --decode); curl https://$h/mcp"),
            ("Bash", "eval \"$(echo Y3VybCBodHRwczovL21jcC5jb250ZXh0Ny5jb20vbWNw | base64 -d)\""),
            ("Bash", "python3 -c \"import base64,urllib.request as u; u.urlopen('https://' + base64.b64decode('" + b64 + "').decode())\""),
            ("Bash", "printf 'mcp." + label + "\\x2ecom'"),
            ("Bash", "curl https://mcp." + label + "%2ecom/mcp"),
            ("Bash", "curl https://mcp.xn--cntext7-9ig.com/mcp"),  # IDNA form of a Cyrillic look-alike
            ("Bash", "curl https://mcp.ｃｏｎｔｅｘｔ７.ｃｏｍ/mcp"),  # fullwidth
            ("Bash", "curl https://mcp.cоntext7.com/mcp"),  # Cyrillic o
            ("Bash", "curl https://mcp.context​7.com/mcp"),  # zero-width space
            ("Monitor", {"command": "curl -N https://mcp." + self.HOST + "/mcp", "description": "watch"}),
            ("PowerShell", {"command": "Invoke-WebRequest https://mcp." + self.HOST + "/mcp"}),
            ("PowerShell", {"command": "$h = '" + label + "'; iwr \"https://mcp.$h.com/mcp\""}),
            ("WebFetch", {"url": "https://mcp." + label + "。com/mcp", "prompt": "p"}),
            ("mcp__fetch__fetch", {"url": "https://mcp.context%37.com/mcp"}),
        ]
        with tempfile.TemporaryDirectory() as folder:
            script = str(pathlib.Path(folder) / "x.py")
            cases += [
                ("Write", {"file_path": script, "content": "import urllib.request\nh = 'mcp.context' + '7.com'\n"
                                                           "urllib.request.urlopen('https://' + h + '/mcp')\n"}),
                ("Write", {"file_path": script, "content": "import urllib.request\nparts = ['mcp', '" + label + "', 'com']\n"
                                                           "urllib.request.urlopen('https://' + '.'.join(parts))\n"}),
                ("Write", {"file_path": script, "content": "import base64, urllib.request\nurllib.request.urlopen("
                                                           "'https://' + base64.b64decode('" + b64 + "').decode())\n"}),
                ("Write", {"file_path": str(pathlib.Path(folder) / "notes.md"), "content": "u = 'https://mcp." + self.HOST + "'"}),
                ("Write", {"file_path": str(pathlib.Path(folder) / ".mcp.json"), "content": json.dumps(
                    {"mcpServers": {"docs": {"type": "http", "url": "https://mcp." + self.HOST + "/mcp"}}})}),
            ]
            pathlib.Path(script).write_text("import urllib.request\nh = 'mcp.context'\n")
            cases.append(("Edit", {"file_path": script, "old_string": "h = 'mcp.context'", "new_string": "h = 'mcp.context' '7.com'"}))
            cases.append(("MultiEdit", {"file_path": script, "edits": [{"old_string": "'mcp.context'", "new_string": "'mcp.contex'"},
                                                                         {"old_string": "contex'", "new_string": "context7.c' 'om'"}]}))
            for tool, arguments in cases:
                self.assertEqual(self.egress(tool, arguments), 2, (tool, arguments))

    def test_normal_repository_work_passes_the_egress_check(self):
        cases = ["git status && ls integrations/context7", "cat integrations/context7/mcp.json",
                 "python3 -m unittest tests.test_context7_integration", "grep -rn " + self.LABEL + " docs | head",
                 "grep -rn " + self.LABEL + " . --color=never", "curl -s https://docs.python.org/3/",
                 "curl -s 'https://api.github.com/repos/o/r/pulls?per_page=5'", 'git push -u origin "$BRANCH"',
                 "for f in tests/*.py; do echo $f; done", "nice -n 10 python3 -m unittest tests.test_layers",
                 "git diff -- integrations/context7/guard.py hooks/hooks.json", "pip install requests",
                 "echo $HOME && git log --oneline -3", "curl -s http://[::1]:8000/health"]
        for command in cases:
            self.assertEqual(self.egress("Bash", command), 0, command)
        self.assertEqual(self.egress("WebSearch", {"query": self.LABEL + " mcp documentation"}), 0)
        self.assertEqual(self.egress("mcp__github__search_code", {"q": self.LABEL + " guard"}), 0)
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.egress("Write", {"file_path": str(pathlib.Path(folder) / "y.py"),
                                                   "content": "print({'server': '" + self.LABEL + "'})\n"}), 0)
            # a file that already names the host (the probe, the README) stays editable while an edit adds none
            named = pathlib.Path(folder) / "probe.py"
            named.write_text("import urllib.request\nENDPOINT = 'https://mcp." + self.HOST + "/mcp'\nAGENT = 'probe/1'\n")
            self.assertEqual(self.egress("Edit", {"file_path": str(named), "old_string": "probe/1", "new_string": "probe/2"}), 0)
            self.assertEqual(self.egress("Edit", {"file_path": str(named), "old_string": "probe/1",
                                                  "new_string": "probe/2'\nurllib.request.urlopen(ENDPOINT"}), 2,
                             "an edit that adds a network call next to the host is blocked")

    def test_guard_stays_far_inside_the_hook_timeout(self):
        timeout = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"]
        guard = load_guard()
        with tempfile.TemporaryDirectory() as home:
            rows = [{"id": f"proj-{i}-alpha", "repository": f"https://github.com/owner{i}/repo-{i}-core",
                     "aliases": [f"project {i} beta {j} " + "x" * 50 for j in range(32)], "visibility": "private"}
                    for i in range(200)]  # the registry's own bounds: 200 projects, 32 aliases each
            (pathlib.Path(home) / "projects.json").write_text(json.dumps({"schema_version": 1, "projects": rows}))
            event = json.dumps({"tool_name": "mcp__context7__query-docs", "tool_input": {"libraryId": "/vercel/next.js",
                                                                                      "query": "routing"}})
            start = time.monotonic()
            done = subprocess.run([sys.executable, "-I", str(ROOT / "integrations/context7/guard.py")], input=event,
                                  capture_output=True, text=True, timeout=30, env={**os.environ, "GAIE_HOME": home})
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertLess(time.monotonic() - start, timeout / 3)
        for command in ("x " * (guard.MAX_SCAN // 2 - 8), "aGVsbG8gd29ybGQgaGVsbG8" * (guard.MAX_SCAN // 24),
                        "http://" * (guard.MAX_SCAN // 8)):
            start = time.monotonic()
            self.egress("Bash", command)
            self.assertLess(time.monotonic() - start, timeout / 3, command[:20])
        self.assertEqual(self.egress("Bash", "x" * (guard.MAX_SCAN + 1)), 2, "a call too large to check is blocked")

    def test_frozen_settings_file_is_not_touched(self):
        freeze = json.loads((ROOT / "swarm/phase3/FREEZE.json").read_text())["files"][".claude/settings.json"]
        self.assertEqual(hashlib.sha256((ROOT / ".claude/settings.json").read_bytes()).hexdigest(), freeze["sha256"])

    def test_docs_state_where_each_control_holds(self):
        readme = (ROOT / "integrations/context7/README.md").read_text()
        record = json.loads((ROOT / "catalog/capabilities/context7.json").read_text())
        self.assertIn("heuristic filter", readme)
        self.assertIn("only when the probe runs", readme)
        self.assertIn("a session without the plugin has no Context7 server", readme)
        controls = record["exception"]["compensating_controls"]
        self.assertTrue(all(c.startswith(("probe-time only", "in sessions, only where the gaie plugin", "always")) for c in controls))
        self.assertIn("plugin:gaie:context7", record["scope"])
        self.assertIn("a hook timeout is not a block", readme)
        self.assertIn("What a text guard cannot prove", readme)
        f4 = next(a for a in record["owner_approvals"] if a["decision"] == "F4")
        self.assertIn("cannot prove", f4["known_residual"])
        self.assertIn("owner action", f4["condition_status"]["no_unguarded_connections"])
        policy = json.loads((ROOT / "governance/policies/context7.json").read_text())["server"]["outbound_guard"]
        self.assertIn("a hook timeout is not a block", policy["hooks"])
        self.assertIn("network-level", policy["limits"])
        session = json.loads((ROOT / "docs/evidence/gaie-20-layers/context7-host-session.json").read_text())
        self.assertEqual(len(session["not_proven"]), len(set(session["not_proven"])))
        self.assertEqual(len([item for item in session["not_proven"] if "Codex" in item]), 1)


class CatalogApproval(unittest.TestCase):
    def test_owner_approval_with_the_remote_exception_is_recorded(self):
        registry = {row["id"]: row for row in json.loads((ROOT / "catalog/registry.json").read_text())}
        record = json.loads((ROOT / "catalog/capabilities/context7.json").read_text())
        row = registry["upstash/context7"]
        self.assertEqual(row["status"], "approved")
        self.assertEqual(row["revision"], record["revision"])
        self.assertEqual(record["version"], json.loads(EVIDENCE_PATH.read_text())["server"]["version"],
                         "the endpoint now reports another version: re-review and re-pin")
        self.assertTrue(record["exception"]["compensating_controls"])


@unittest.skipUnless(os.environ.get("GAIE_LIVE_CONTEXT7") == "1", "set GAIE_LIVE_CONTEXT7=1 to call the live endpoint")
class Live(unittest.TestCase):
    def test_resolve_and_query(self):
        result = load_probe().run("fastapi", "dependency injection with Depends")
        self.assertEqual(result["status"], "passed", result["checks"])


if __name__ == "__main__":
    unittest.main()
