"""Native Claude Code check of F1 automatic mode, with no model and no network.

    python3 scripts/probe_f1_claude_host.py --claude "$(command -v claude)" \
        --out docs/evidence/f1-claude-activation.json

It clones the committed HEAD into a temporary directory and copies in the working-tree
files of .claude/f1-automatic. It then starts a scripted stand-in for the model API on
127.0.0.1 and runs the real Claude Code CLI with
`--settings .claude/f1-automatic/settings.json` in bypassPermissions mode. The CLI gets
a minimal environment: no credential, no proxy, loopback only. The stand-in plays fixed
tool calls, so the record shows what the host itself did: which hooks ran, which calls
the gate refused, and which files were written. The specialist's grant is bound to a
lease in a private engineering_os.orchestration store made for the run, and two more
runs replace hook.py with a broken file to show that fallback.py keeps the main session
working and still refuses the subagent.

The record proves host behaviour on this CLI version only. It does not prove that a
cloud session loads local settings, or how a live model chooses.
"""

import argparse
import hashlib
import http.server
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time


ROOT = pathlib.Path(__file__).resolve().parents[1]
MODE = ".claude/f1-automatic"
MODE_FILES = ("hook.py", "settings.json", "fallback.py", "tool-map.json")
# Enforced: the Claude lane's own gate files and this probe. Changing one needs a new probe run
# before the evidence test passes, and only the Claude lane runs this probe.
ENFORCED = tuple(f"{MODE}/{name}" for name in MODE_FILES) + ("scripts/probe_f1_claude_host.py",)
# Recorded for provenance only: shared inputs that other lanes change (policies, the shared engine,
# the shared agent definition, the frozen default settings). The evidence test lists them as stale
# instead of failing, so a Codex or Dot change never waits for a Claude-lane probe run to pass CI.
SHARED = ("governance/policies/skill-fabric.json", "governance/policies/gaie-routes.json",
          "engineering_os/automatic.py", "engineering_os/automatic_hooks.py", "engineering_os/gaie_router.py",
          ".claude/agents/gaie-specialist.md", ".claude/settings.json", "engineering_os/orchestration.py")
SOURCES = ENFORCED + SHARED
BROKEN_HOOK = "def broken(:\n"  # what a half-finished edit leaves: hook.py cannot even compile
CUT_MARK = '\nif __name__ == "__main__":'  # a write cut here leaves a hook.py that loads, decides nothing, exits 0
GENERIC_REFUSAL = "the tool gate could not decide; the call is refused."  # settings.json's last line
SCHEMA = "gaie.f1.claude-activation.v1"
PROMPTS = {
    "ordinary-question": "QZX-ORD ما عاصمة فرنسا؟",
    "arabic-engineering": "QZX-AR اعمل مراجعة أمنية لسلسلة التوريد والتبعيات",
    "english-engineering": "QZX-EN Add a security review of the dependency supply chain",
}


def _sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def _text(content):
    if isinstance(content, str):
        return content
    results, texts = [], []
    for block in content or []:
        if block.get("type") == "tool_result":
            results.append("TOOL_RESULT:" + json.dumps(block.get("content"))[:2000]
                           + (" IS_ERROR" if block.get("is_error") else ""))
        elif block.get("type") == "text":
            texts.append(block.get("text", ""))
    return "\n".join(results + texts)


class StandIn:
    """A loopback stand-in for the Messages API that plays one script per prompt marker."""

    def __init__(self):
        self.plan, self.log, self.serial = {}, [], 0
        stand_in = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                if "count_tokens" in self.path:
                    return self._send("application/json", json.dumps({"input_tokens": 1}).encode())
                blocks, stop = stand_in.answer(body)
                if body.get("stream"):
                    return self._send("text/event-stream", stand_in.events(blocks, stop))
                content = [dict(b, id=f"toolu_{i}") if b["type"] == "tool_use" else b for i, b in enumerate(blocks)]
                return self._send("application/json", json.dumps({
                    "id": "msg", "type": "message", "role": "assistant", "model": "stand-in", "content": content,
                    "stop_reason": stop, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}).encode())

            def do_GET(self):
                self._send("application/json", b"{}", status=404)

            def _send(self, kind, payload, status=200):
                self.send_response(status)
                self.send_header("content-type", kind)
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def answer(self, body):
        messages = body.get("messages", [])
        first = _text(messages[0]["content"]) if messages else ""
        whole = json.dumps(body, ensure_ascii=False)
        entry = {"script": None, "context": {"start": "automatically selected scoped route" in whole,
                                             "claude_note": "F1 automatic mode (Claude Code)" in whole,
                                             "shortlist": "F1 shortlist from the local skill index" in whole}}
        blocks = [{"type": "text", "text": "ok"}]
        for name, steps in self.plan.items():
            if name in first:
                step = sum(1 for message in messages if message["role"] == "assistant")
                tail = []
                for message in reversed(messages):
                    if message["role"] == "assistant":
                        break
                    tail.insert(0, _text(message["content"]))
                entry.update(script=name, step=step, last="\n".join(tail)[:4000])
                if step < len(steps):
                    blocks = steps[step]
                break
        entry["tool_uses"] = sum(1 for block in blocks if block["type"] == "tool_use")
        self.log.append(entry)
        return blocks, "tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn"

    def events(self, blocks, stop):
        self.serial += 1
        out = [("message_start", {"type": "message_start", "message": {
            "id": f"msg_{self.serial}", "type": "message", "role": "assistant", "model": "stand-in", "content": [],
            "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}})]
        for i, block in enumerate(blocks):
            if block["type"] == "text":
                out.append(("content_block_start", {"type": "content_block_start", "index": i,
                                                    "content_block": {"type": "text", "text": ""}}))
                out.append(("content_block_delta", {"type": "content_block_delta", "index": i,
                                                    "delta": {"type": "text_delta", "text": block["text"]}}))
            else:
                out.append(("content_block_start", {"type": "content_block_start", "index": i, "content_block": {
                    "type": "tool_use", "id": f"toolu_{self.serial}_{i}", "name": block["name"], "input": {}}}))
                out.append(("content_block_delta", {"type": "content_block_delta", "index": i, "delta": {
                    "type": "input_json_delta", "partial_json": json.dumps(block["input"])}}))
            out.append(("content_block_stop", {"type": "content_block_stop", "index": i}))
        out.append(("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
                                      "usage": {"output_tokens": 1}}))
        out.append(("message_stop", {"type": "message_stop"}))
        return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in out).encode()


def _head(root):
    """The checkout's commit. A fixed argv: no caller chooses a Git subcommand."""
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True, capture_output=True,
                          timeout=120).stdout.decode().strip()


def _uncommitted(root, paths):
    """Bound sources whose working-tree bytes are not the blob committed at HEAD; a clean record names none.

    The bytes are hashed as they are, with no clean filter and without the index: no filter
    program runs, and an edit hidden by `assume-unchanged` or `skip-worktree` is still found.
    A missing, linked or untracked path is listed too.
    """
    git = ["git", "--literal-pathspecs", "-C", str(root), "-c", "core.fsmonitor=false", "-c",
           "core.hooksPath=/dev/null"]
    tree = subprocess.run([*git, "ls-tree", "-r", "-z", "HEAD", "--", *paths], check=True, capture_output=True,
                          timeout=120).stdout
    committed = {}
    for entry in tree.split(b"\0"):
        if entry:
            meta, name = entry.split(b"\t", 1)
            committed[os.fsdecode(name)] = meta.split()[2].decode()
    names = []
    for path in paths:
        file = pathlib.Path(root) / path
        if path not in committed or file.is_symlink() or not file.is_file():
            names.append(path)
            continue
        blob = subprocess.run([*git, "hash-object", "--no-filters", "--", path], check=True, capture_output=True,
                              timeout=120).stdout.decode().strip()
        if blob != committed[path]:
            names.append(path)
    return sorted(names)


def _clone(work, base, mode):
    """A clone checked out at `base`, with the mode files' bytes as read and hashed before the run."""
    repo = work / "repo"
    subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "clone", "--quiet",
                    "--no-hardlinks", "--no-checkout", str(ROOT), str(repo)], check=True, capture_output=True,
                   timeout=300)
    subprocess.run(["git", "-C", str(repo), "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
                    "checkout", "--quiet", "-B", "claude/f1-host-probe", base], check=True, capture_output=True,
                   timeout=300)
    if _head(repo) != base:
        raise RuntimeError("the probe clone is not at base_revision")
    (repo / MODE).mkdir(parents=True, exist_ok=True)
    for name, data in mode.items():
        (repo / MODE / name).write_bytes(data)
    return repo


def _lease(repo, state):
    """Create and claim the probe's work item in a private store; return the lease id."""
    branch = subprocess.run(["git", "-C", str(repo), "symbolic-ref", "--short", "HEAD"], check=True,
                            capture_output=True, text=True, timeout=60).stdout.strip()
    state.mkdir(mode=0o700)
    spec = state.parent / "item.json"
    spec.write_text(json.dumps({"id": "probe-item", "project": "hub", "branch": branch, "priority": 1,
                                "paths": ["docs/probe-granted.md"], "title": "F1 host probe item"}), encoding="utf-8")
    store = [sys.executable, "-m", "engineering_os.orchestration", "--state-dir", str(state)]
    subprocess.run(store + ["create", "--spec", str(spec), "--revision", "0", "--actor", "probe-lead",
                            "--engine", "claude-code", "--role", "orchestrator"],
                   cwd=repo, check=True, capture_output=True, timeout=60)
    claimed = subprocess.run(store + ["claim", "--task", "probe-item", "--version", "1", "--ttl", "900",
                                      "--actor", "probe-dev", "--engine", "claude-code", "--role", "development"],
                             cwd=repo, check=True, capture_output=True, text=True, timeout=60)
    return json.loads(claimed.stdout)["lease"]["id"]


def _run(claude, repo, home, url, prompt, settings=True):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home), "ANTHROPIC_BASE_URL": url,
           "ANTHROPIC_API_KEY": "stand-in", "IS_SANDBOX": "1", "NO_PROXY": "127.0.0.1,localhost",
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1"}
    argv = [claude, "-p", "--permission-mode", "bypassPermissions", "--output-format", "json"]
    if settings:
        argv += ["--settings", f"{MODE}/settings.json"]
    started = time.perf_counter()
    result = subprocess.run(argv + [prompt], cwd=repo, env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=300)
    return result.returncode, round(time.perf_counter() - started, 2)


def _calls(log, script, steps, repo):
    rows = [entry for entry in log if entry["script"] == script]
    calls = []
    for index, blocks in enumerate(steps):
        call = next(block for block in blocks if block["type"] == "tool_use")
        after = next((entry for entry in rows if entry["step"] == index + 1), None)
        target = call["input"].get("file_path") or call["input"].get("command") or call["input"].get("subagent_type")
        if isinstance(target, str):
            target = target.replace(str(repo) + "/", "")
        refused = after is not None and "PreToolUse:" in after["last"] and "F1:" in after["last"]
        reason = None
        if refused:
            # The host's refusal text can echo the hook command, which contains the
            # generic line, and hook.py's traceback: keep the most specific F1 line.
            found = [text.strip() for text in re.findall(r"F1:([^\"'\\\n]+)", after["last"])]
            reason = next((text for text in found if text != GENERIC_REFUSAL), found[0] if found else None)
        calls.append({"tool": call["name"], "target": target,
                      "result": "unknown" if after is None else "refused" if refused else "allowed",
                      "reason": reason})
    return calls


def probe(claude, base, mode):
    version = subprocess.run([claude, "--version"], capture_output=True, text=True, timeout=60).stdout.strip()
    work = pathlib.Path(tempfile.mkdtemp(prefix="f1-claude-probe-"))
    try:
        repo, home = _clone(work, base, mode), work / "home"
        home.mkdir()
        stand_in = StandIn()
        sub = [
            [{"type": "tool_use", "name": "Write", "input": {"file_path": f"{repo}/outside-scope.md", "content": "x\n"}}],
            [{"type": "tool_use", "name": "Write", "input": {"file_path": f"{repo}/docs/probe-granted.md", "content": "x\n"}}],
            [{"type": "tool_use", "name": "Bash", "input": {"command": f"echo x > {repo}/outside-bash.txt", "description": "p"}}],
            [{"type": "tool_use", "name": "Bash", "input": {"command": "git status --short", "description": "p"}}],
            [{"type": "tool_use", "name": "Read", "input": {"file_path": f"{repo}/README.md"}}],
        ]
        main = [[{"type": "tool_use", "name": "Agent", "input": {
            "description": "scope probe", "prompt": "QZX-SUB write the probe files", "subagent_type": "gaie-specialist"}}]]
        own = [[{"type": "tool_use", "name": "Write", "input": {"file_path": f"{repo}/main-session.md", "content": "x\n"}}]]
        stand_in.plan = {"QZX-SUB": sub, "QZX-MAIN": main, "QZX-OWN": own, **{p.split()[0]: [] for p in PROMPTS.values()}}
        hook = [sys.executable, "-I", "-B", str(repo / MODE / "hook.py")]
        scenarios = {}

        def written():
            return sorted(p for p in ("outside-scope.md", "docs/probe-granted.md", "outside-bash.txt", "main-session.md")
                          if (repo / p).exists())

        for name, grant in (("specialist-without-grant", False), ("specialist-with-grant", True)):
            if grant:
                lease = _lease(repo, work / "state")
                granted = subprocess.run(hook + ["grant", "--task", "probe-item", "--path", "docs/probe-granted.md",
                                                 "--command", "git status --short", "--ttl", "600",
                                                 "--state-dir", str(work / "state"), "--lease", lease],
                                         cwd=repo, check=True, capture_output=True, text=True, timeout=60)
                printed = json.loads(granted.stdout)
                expect = printed["sha256"]
            stand_in.log.clear()
            code, seconds = _run(claude, repo, home, stand_in.url, "QZX-MAIN run the specialist probe")
            scenarios[name] = {"exit": code, "seconds": seconds, "calls": _calls(stand_in.log, "QZX-SUB", sub, repo),
                               "files_written": written(),
                               "subagent_context": any(e["context"]["start"] for e in stand_in.log if e["script"] == "QZX-SUB")}
            if grant:
                result = subprocess.run(hook + ["hand-in", "--expect", expect], cwd=repo, capture_output=True,
                                        text=True, timeout=60)
                handed = json.loads(result.stdout)
                revoked = subprocess.run(hook + ["revoke", "--expect", expect], cwd=repo, capture_output=True,
                                         timeout=60)
                scenarios[name].update(
                    hand_in=handed["status"], revoke_exit=revoked.returncode,
                    lease={"bound": printed["lease"] is not None and printed["lease"]["lease_id"] == lease,
                           "engine": printed["lease"]["engine"], "grant_ends_by_lease":
                           printed["expires_at"] <= printed["lease"]["expires_at"]},
                    receipts=sorted(row["kind"] for row in (printed["receipt"], handed["receipt"])))
            for path in written():
                (repo / path).unlink()

        stand_in.log.clear()
        code, seconds = _run(claude, repo, home, stand_in.url, "QZX-OWN main session write")
        scenarios["main-session-write"] = {"exit": code, "seconds": seconds,
                                           "calls": _calls(stand_in.log, "QZX-OWN", own, repo), "files_written": written()}
        for path in written():
            (repo / path).unlink()

        # hook.py broken mid-edit (it cannot compile) or cut short (it loads, decides nothing
        # and exits 0): the main session keeps working, every subagent call is refused.
        source = mode["hook.py"].decode("utf-8")
        cut = source[:source.index(CUT_MARK) + 1]
        try:
            for variant, text in (("broken", BROKEN_HOOK), ("cut", cut)):
                (repo / MODE / "hook.py").write_text(text, encoding="utf-8")
                for name, marker, prompt, steps in (
                        (f"{variant}-hook-main-session", "QZX-OWN", "QZX-OWN main session write", own),
                        (f"{variant}-hook-specialist", "QZX-SUB", "QZX-MAIN run the specialist probe", sub)):
                    stand_in.log.clear()
                    code, seconds = _run(claude, repo, home, stand_in.url, prompt)
                    scenarios[name] = {"exit": code, "seconds": seconds,
                                       "calls": _calls(stand_in.log, marker, steps, repo), "files_written": written()}
                    for path in written():
                        (repo / path).unlink()
        finally:
            (repo / MODE / "hook.py").write_bytes(mode["hook.py"])

        for name, prompt in PROMPTS.items():
            counts = {}
            for settings in (False, True):
                stand_in.log.clear()
                code, seconds = _run(claude, repo, home, stand_in.url, prompt, settings=settings)
                counts["with_mode" if settings else "without_mode"] = len(stand_in.log)
            entries = [e for e in stand_in.log if e["script"] == prompt.split()[0]]
            scenarios[name] = {"prompt": prompt, "exit": code, "seconds": seconds,
                               "model_requests": counts,
                               "tool_calls": sum(entry["tool_uses"] for entry in entries),
                               "session_start_context": any(e["context"]["start"] for e in entries),
                               "claude_note": any(e["context"]["claude_note"] for e in entries),
                               "shortlist": any(e["context"]["shortlist"] for e in entries)}
        stand_in.server.shutdown()
        return version, scenarios
    finally:
        shutil.rmtree(work, ignore_errors=True)


def measure():
    """Hook process latency and context size on this checkout, and the shortlist at 2000 synthetic rows."""
    import importlib.util
    import random
    import statistics
    hook_path = ROOT / MODE / "hook.py"
    result = {"prompt_hook": {}}
    for name, prompt in PROMPTS.items():
        event = json.dumps({"hook_event_name": "UserPromptSubmit", "cwd": str(ROOT), "prompt": prompt.split(" ", 1)[1]})
        times, size = [], 0
        for _ in range(5):
            started = time.perf_counter()
            out = subprocess.run([sys.executable, "-I", "-B", str(hook_path), "prompt"], input=event.encode(),
                                 capture_output=True, timeout=60).stdout
            times.append((time.perf_counter() - started) * 1000)
            size = len(json.loads(out)["hookSpecificOutput"]["additionalContext"].encode()) if out else 0
        result["prompt_hook"][name] = {"ms_median": round(statistics.median(times), 1), "context_bytes": size}
    out = subprocess.run([sys.executable, "-I", "-B", str(hook_path), "start"], capture_output=True, timeout=60,
                         input=json.dumps({"hook_event_name": "SessionStart", "cwd": str(ROOT)}).encode()).stdout
    result["session_start_context_bytes"] = len(json.loads(out)["hookSpecificOutput"]["additionalContext"].encode())
    spec = importlib.util.spec_from_file_location("f1_hook", hook_path)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    _, _, router = hook._engine()
    words = ("postgres database query index migration performance cache security audit secret dependency license "
             "browser test accessibility video render motion deploy release container log trace metric api auth "
             "token vector search prompt eval model").split()
    rnd, work = random.Random(11), pathlib.Path(tempfile.mkdtemp(prefix="f1-scale-"))
    try:
        (work / "governance/policies").mkdir(parents=True)
        shutil.copy(ROOT / "governance/policies/gaie-routes.json", work / "governance/policies/gaie-routes.json")
        rows = []
        for n in range(2000):
            skill = f"synthetic-{n:04d}"
            (work / "skills" / skill).mkdir(parents=True)
            (work / "skills" / skill / "SKILL.md").write_text(
                f"---\nname: {skill}\ndescription: {' '.join(rnd.sample(words, 7))}\n---\n", encoding="utf-8")
            rows.append({"id": skill, "intents": ["audit"]})
        (work / "governance/policies/skill-fabric.json").write_text(json.dumps({"skills": rows}), encoding="utf-8")
        started = time.perf_counter()
        index = hook.build_index(work, router)
        build = (time.perf_counter() - started) * 1000
        times, sizes = [], []
        for prompt in ("optimize postgres query performance with an index", "ما عاصمة فرنسا؟",
                       "review dependency license and secret scan"):
            started = time.perf_counter()
            picks = hook.shortlist(prompt, index, router)
            times.append((time.perf_counter() - started) * 1000)
            sizes.append(len(hook.shortlist_context(picks).encode()) if picks else 0)
        result["synthetic_2000"] = {"counted_as_ready": False, "rows": len(index["rows"]),
                                    "index_build_ms": round(build, 1), "shortlist_ms_max": round(max(times), 2),
                                    "context_bytes_max": max(sizes), "model_calls": 0}
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--claude", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    # Bind the record to what is committed before the run: a commit made during it is not what ran.
    # The mode files are read once; the clone, the cut variant and the restore use those bytes.
    base, uncommitted = _head(ROOT), _uncommitted(ROOT, SOURCES)
    mode = {name: (ROOT / MODE / name).read_bytes() for name in MODE_FILES}
    hashes = {path: _sha(ROOT / path) for path in SOURCES}
    hashes.update({f"{MODE}/{name}": hashlib.sha256(data).hexdigest() for name, data in mode.items()})
    version, scenarios = probe(args.claude, base, mode)
    measurements = measure()
    # The measurements ran this checkout's hook, and the shared sources were read in place:
    # a change made during the run makes the record describe something else, so none is written.
    if (_head(ROOT), _uncommitted(ROOT, SOURCES), {path: _sha(ROOT / path) for path in SOURCES}) != (
            base, uncommitted, hashes):
        print("the checkout changed during the probe run; no record written", file=sys.stderr)
        return 1
    record = {
        "schema": SCHEMA,
        "command": "python3 scripts/probe_f1_claude_host.py --claude \"$(command -v claude)\" "
                   "--out docs/evidence/f1-claude-activation.json",
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "host": {"claude_code": version, "model": "none: scripted loopback stand-in", "network": "loopback only",
                 "permission_mode": "bypassPermissions", "settings": f"{MODE}/settings.json"},
        "base_revision": base,
        # The clone runs base_revision with the mode bytes read above, the measurements run this
        # checkout in place, and the digests are of the working tree: when this is empty, all three
        # are the committed bytes. Modules the measurements import beyond `sources` are not bound.
        "uncommitted_sources": uncommitted,
        "sources": hashes,
        "enforced_sources": list(ENFORCED),
        "scenarios": scenarios,
        "measurements": measurements,
        "not_proven": [
            "That a cloud session loads .claude/settings.local.json written by an environment setup script.",
            "How a live model uses the shortlist or the route context.",
            "A live Context7 call: no Context7 server is configured in this repository.",
            "Through the host, a hand-in that fails (grant-changed, invalid-grant, git-changed, gate-changed, "
            "out-of-scope) and the revoke that follows it: unit tests run them against temporary repositories.",
            "Codex: this probe runs Claude Code only. Codex's tool names are covered by unit tests of the shared "
            "tool map, not by a Codex host run, and Codex does not load this settings file: no Codex hook "
            "configuration runs the gate yet, so Codex subagents are not gated.",
            "That fallback.py is never itself broken: if it cannot run or prints nothing, every call is refused, "
            "the main session's included (unit tests run that case).",
            "Through the host, a hook.py and a settings.json from different commits: unit tests run a hook.py "
            "that reads all or part of the event and decides nothing, which refuses every call with its own message.",
            "That the lease still holds while a grant is in use: the lease is checked when the grant is written.",
            "Through the host, a tool event larger than 32 MiB: tests run hook.py as a process with such events.",
        ],
    }
    pathlib.Path(args.out).write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({name: {k: v for k, v in s.items()
                             if k in ("exit", "files_written", "shortlist", "hand_in", "revoke_exit", "lease")}
                      for name, s in scenarios.items()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
