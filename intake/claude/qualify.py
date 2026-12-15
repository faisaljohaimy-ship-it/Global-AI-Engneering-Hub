"""Qualify the Claude-lane intake batch on synthetic data, without a model call.

    python3 -I intake/claude/qualify.py                 # print the result
    python3 -I intake/claude/qualify.py --write          # also write the evidence file
    GAIE_F1_OTEL_PYTHON=<venv>/bin/python python3 -I intake/claude/qualify.py --write

Every fixture is generated in a private temporary directory and removed afterwards.
The checks run each tool's script with the flags its SKILL.md documents, on synthetic
fixtures. They read standard output instead of the report file the session-usage
SKILL.md writes, and do not pass its `--since 7d` window. Nothing reaches the network:
docs_drift runs git locally, the analyzer reads files only and the span check uses
only the SDK's in-memory exporter.

Exit status: 1 when any check fails. A skipped check (no Node.js 18, or no hash-pinned
OpenTelemetry SDK) is reported on stderr; with --write it also exits 1 and writes nothing,
so the evidence file is only written when every check ran and passed.
"""

import argparse
import contextlib
import hashlib
import json
import os
import pathlib
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import gaie_router, skill_fabric  # noqa: E402
from engineering_os.on_demand import AmbiguousMatch, Index  # noqa: E402

MANIFEST = HERE / "manifest.json"
EVIDENCE = ROOT / "docs/evidence/f1-claude-intake.json"
SKILLS = HERE / "skills"
POLICY = ROOT / "governance/policies/skill-fabric.json"
TIMEOUT = 60
ENV_MARKER = "SYNTHETIC-ENV-VALUE"  # a fixture .env value the docs tool must never print
PROMPT_MARK = "SYNTHETIC-PROMPT-TEXT"
OTEL_PACKAGES = ("opentelemetry-api", "opentelemetry-sdk", "opentelemetry-semantic-conventions", "typing-extensions")

# (case, prompt, intent, expected route). "needs-clarification" is what the router
# returns when a prompt explicitly matches more than one scoped skill.
CLARIFY = "needs-clarification"
SELECTION_CASES = (
    ("docs-en", "audit the README documentation for drift", "audit", "docs-sync-audit"),
    ("docs-ar", "راجع التوثيق القديم", "audit", "docs-sync-audit"),
    ("usage-en", "audit session token usage and cache", "audit", "session-usage-report"),
    ("usage-ar", "راجع استهلاك التوكنات في الجلسات", "audit", "session-usage-report"),
    ("otel-en", "audit the OpenTelemetry instrumentation contract", "audit", "otel-trace-check"),
    ("otel-ar", "افحص التتبع وتحقق من العقد", "audit", "otel-trace-check"),
    ("existing-postgres", "audit postgres indexes", "audit", "postgres-index-review"),
    ("existing-validator", "audit the skill frontmatter", "audit", "skill-intake-validation"),
    ("existing-token-budget", "audit the prompt token budget", "audit", "prompt-token-budget-review"),
    ("existing-screenshot", "audit screenshot drift", "audit", "screenshot-drift-review"),
    ("conflict-with-codex-row", "audit session prompt token budget", "audit", CLARIFY),
    ("conflict-between-lane-rows", "audit stale docs and session token usage", "audit", CLARIFY),
    ("ordinary-en", "what is the capital of France", "audit", None),
    ("ordinary-ar", "كيف حالك اليوم", "audit", None),
    ("one-group-only", "audit the docs", "audit", None),
    ("intent-gate", "audit the README documentation for drift", "build", None),
)


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def load_manifest():
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def merged_policy(manifest=None):
    """The shared policy as Codex would write it after consolidating this lane."""
    manifest = manifest or load_manifest()
    policy = json.loads(POLICY.read_text(encoding="utf-8"))
    policy["skills"] = policy["skills"] + manifest["proposed_skill_rows"]
    return policy


@contextlib.contextmanager
def consolidated(manifest=None):
    """Point the shared index's own loader at a private consolidated copy.

    The canonical skills and this lane's skill folders are copied into a temporary
    root, the merged policy is written beside them, and skill_fabric validates and
    selects from that copy. The repository files are not changed.
    """
    manifest = manifest or load_manifest()
    with tempfile.TemporaryDirectory(prefix="f1-claude-consolidated-") as scratch:
        scratch = pathlib.Path(scratch)
        skills = scratch / "skills"
        shutil.copytree(ROOT / "skills", skills, ignore=shutil.ignore_patterns("__pycache__"))
        for row in manifest["proposed_skill_rows"]:
            shutil.copytree(SKILLS / row["id"], skills / row["id"], ignore=shutil.ignore_patterns("__pycache__"))
        policy = scratch / "skill-fabric.json"
        policy.write_text(json.dumps(merged_policy(manifest), ensure_ascii=False), encoding="utf-8")
        with mock.patch.object(skill_fabric, "_paths", return_value=(policy, skills)):
            yield


def route(prompt, intent):
    """The router's own on-demand step: one scoped skill, none, or a clarification."""
    try:
        row = skill_fabric.on_demand_skill(gaie_router.normalize(prompt), intent)
    except AmbiguousMatch:
        return CLARIFY
    return row["id"] if row else None


def selection_index(manifest=None):
    return Index([row for row in merged_policy(manifest)["skills"] if "triggers" in row])


def _run(argv, cwd=None, env=None):
    clean = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8", "HOME": str(cwd or tempfile.gettempdir())}
    clean.update(env or {})
    return subprocess.run(argv, cwd=cwd, env=clean, text=True, capture_output=True, timeout=TIMEOUT, check=False)


# ---------------------------------------------------------------- docs drift

def docs_fixture(root):
    root = pathlib.Path(root)
    (root / "src").mkdir(parents=True)
    (root / "README.md").write_text(
        "# Synthetic\n\n```sh\nnpm run build\nnpm run deploy\n```\n\nSee [guide](docs/guide.md). Set `API_URL` first.\n")
    (root / "package.json").write_text('{"name": "synthetic", "scripts": {"build": "node build.js"}}\n')
    (root / "build.js").write_text("console.log(1)\n")
    (root / "src/index.js").write_text("const base = process.env.API_BASE;\nmodule.exports = base;\n")
    (root / ".env.example").write_text(f"API_URL={ENV_MARKER}\n")
    for argv in (["git", "init", "-q"], ["git", "add", "-A"],
                 ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                  "-c", "commit.gpgsign=false", "commit", "-q", "-m", "fixture"]):
        result = _run(argv, cwd=root)
        if result.returncode:
            raise RuntimeError(f"fixture git step failed: {result.stderr.strip()}")
    return root


def run_docs_drift(repo):
    script = SKILLS / "docs-sync-audit/scripts/docs_drift.py"
    result = _run([sys.executable, "-I", str(script), "--repo", str(repo), "--format", "json"], cwd=repo)
    data = json.loads(result.stdout) if result.returncode == 0 else {}
    findings = sorted((row["kind"], row["detail"].split("`")[1]) for row in data.get("findings", []))
    return {
        "exit": result.returncode,
        "findings": [{"kind": kind, "subject": subject} for kind, subject in findings],
        "env_value_printed": ENV_MARKER in result.stdout + result.stderr,
    }


DOCS_EXPECTED = [
    {"kind": "broken-link", "subject": "docs/guide.md"},
    {"kind": "documented-unused-env", "subject": "API_URL"},
    {"kind": "missing-script", "subject": "deploy"},
    {"kind": "undocumented-env", "subject": "API_BASE"},
]


# ------------------------------------------------------------ session usage

def _usage(uncached, create, read, output):
    return {"input_tokens": uncached, "cache_creation_input_tokens": create,
            "cache_read_input_tokens": read, "output_tokens": output}


def _assistant(uuid, request, stamp, usage, content=None):
    return {"type": "assistant", "uuid": uuid, "requestId": request, "sessionId": "s1", "timestamp": stamp,
            "message": {"id": f"msg_{request}", "role": "assistant",
                        "content": content or [{"type": "text", "text": "x"}], "usage": usage}}


def sessions_fixture(root):
    """One session: a prompt, one request streamed in three entries (the last carries the
    final output count), a skill call, a resumed copy in a second file, a corrupt line and
    one Explore subagent request."""
    project = pathlib.Path(root) / "proj-a"
    (project / "s1/subagents").mkdir(parents=True)
    first = _usage(10, 100, 900, 5)
    lines = [
        {"type": "user", "uuid": "u1", "sessionId": "s1", "timestamp": "2026-12-01T10:00:00Z",
         "message": {"role": "user", "content": f"{PROMPT_MARK} measure usage"}},
        _assistant("a1", "r1", "2026-12-01T10:00:01Z", first,
                   [{"type": "tool_use", "id": "t1", "name": "Skill", "input": {"skill": "pdf"}}]),
        _assistant("a2", "r1", "2026-12-01T10:00:02Z", first),
        _assistant("a3", "r1", "2026-12-01T10:00:03Z", _usage(10, 100, 900, 120)),
    ]
    text = "\n".join(json.dumps(line) for line in lines) + "\n{not json\n"
    (project / "s1.jsonl").write_text(text)
    (project / "s2.jsonl").write_text(json.dumps(lines[-1]) + "\n")
    (project / "s1/subagents/agent-x.jsonl").write_text(
        json.dumps(_assistant("b1", "r2", "2026-12-01T10:00:04Z", _usage(20, 0, 0, 30))) + "\n")
    (project / "s1/subagents/agent-x.meta.json").write_text('{"agentType": "Explore"}\n')
    return pathlib.Path(root)


def node_major():
    node = shutil.which("node")
    if not node:
        return None
    result = _run([node, "--version"])
    match = re.match(r"v(\d+)\.", result.stdout.strip())
    return int(match.group(1)) if match else None


def run_session_report(transcripts):
    script = SKILLS / "session-usage-report/scripts/analyze-sessions.mjs"
    result = _run([shutil.which("node"), str(script), "--dir", str(transcripts), "--json"], cwd=transcripts)
    data = json.loads(result.stdout) if result.returncode == 0 else {}
    overall = data.get("overall", {})
    return {
        "exit": result.returncode,
        "api_calls": overall.get("api_calls"),
        "input_tokens": {key: overall.get("input_tokens", {}).get(key) for key in ("uncached", "cache_create", "cache_read", "pct_cached")},
        "output_tokens": overall.get("output_tokens"),
        "by_subagent_type": sorted(data.get("by_subagent_type", {})),
        "by_skill": sorted(data.get("by_skill", {})),
        # The raw report quotes prompts; the skill keeps it private for that reason.
        "raw_report_contains_prompt_text": PROMPT_MARK in result.stdout,
    }


SESSION_EXPECTED = {
    "exit": 0, "api_calls": 2, "output_tokens": 150,
    "input_tokens": {"uncached": 30, "cache_create": 100, "cache_read": 900, "pct_cached": 87.4},
    "by_subagent_type": ["Explore"], "by_skill": ["pdf"], "raw_report_contains_prompt_text": True,
}


# --------------------------------------------------------------- span check

HANDLER = '''from opentelemetry import trace
tracer = trace.get_tracer("synthetic")
def drive():
    with tracer.start_as_current_span("http.request"):
        with tracer.start_as_current_span("db.query") as span:
            span.set_attribute("db.system", "postgresql")
def broken():
    with tracer.start_as_current_span("http.request"):
        with tracer.start_as_current_span("db.query"):
            raise RuntimeError("synthetic failure")
'''
CONTRACT = {"exact": True, "spans": [
    {"name": "http.request", "parent": None},
    {"name": "db.query", "parent": "http.request", "attributes": {"db.system": "postgresql"}, "status": "UNSET"}]}


def otel_python():
    """The interpreter that holds the hash-pinned SDK, or None."""
    configured = os.environ.get("GAIE_F1_OTEL_PYTHON")
    if configured:
        return configured
    probe = _run([sys.executable, "-I", "-c", "import opentelemetry.sdk.trace"])
    return sys.executable if probe.returncode == 0 else None


def otel_versions(python):
    code = ("import importlib.metadata as m, json; print(json.dumps({n: m.version(n) for n in %r}))" % (OTEL_PACKAGES,))
    result = _run([python, "-I", "-c", code])
    return json.loads(result.stdout) if result.returncode == 0 else {}


def run_trace_check(python, workdir):
    workdir = pathlib.Path(workdir)
    (workdir / "handler.py").write_text(HANDLER)
    (workdir / "contract.json").write_text(json.dumps(CONTRACT))
    (workdir / "bad.json").write_text('{"spans": []}')
    script = SKILLS / "otel-trace-check/scripts/check_spans.py"

    def check(call, contract):
        result = _run([python, "-I", str(script), "--module", str(workdir / "handler.py"), "--call", call,
                       "--contract", str(workdir / contract)], cwd=workdir)
        try:
            data = json.loads(result.stdout)
        except ValueError:
            data = {}
        return result.returncode, data

    passed, good = check("drive", "contract.json")
    failed, bad = check("broken", "contract.json")
    error, _ = check("drive", "bad.json")
    return {
        "pass_case": {"exit": passed, "status": good.get("status"),
                      "spans": sorted((span["name"], span["parent"]) for span in good.get("spans", []))},
        "broken_case": {"exit": failed, "status": bad.get("status"), "raised": bad.get("raised"),
                        "problems": len(bad.get("problems", []))},
        "invalid_contract_exit": error,
    }


OTEL_EXPECTED = {
    "pass_case": {"exit": 0, "status": "pass", "spans": [("db.query", "http.request"), ("http.request", None)]},
    "broken_case": {"exit": 1, "status": "fail", "raised": "RuntimeError", "problems": 3},
    "invalid_contract_exit": 2,
}


# ------------------------------------------------------------------ evidence

def source_files():
    files = sorted(path for path in HERE.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    return {path.relative_to(ROOT).as_posix(): sha256(path) for path in files}


def selection_report(manifest):
    with consolidated(manifest):
        data, _ = skill_fabric.load()
        cases = []
        for case, prompt, intent, expected in SELECTION_CASES:
            cases.append({"case": case, "intent": intent, "expected": expected, "selected": route(prompt, intent),
                          "model_calls": 0, "tool_calls": 0})
        started = time.perf_counter()
        for _, prompt, intent, _ in SELECTION_CASES:
            route(prompt, intent)
        route_ms = (time.perf_counter() - started) / len(SELECTION_CASES) * 1e3
    index = selection_index(manifest)
    tokens = [gaie_router.normalize(prompt) for _, prompt, _, _ in SELECTION_CASES]
    rounds = 1000
    started = time.perf_counter()
    for _ in range(rounds):
        for words in tokens:
            index.select(words, "audit")
    lookup_us = (time.perf_counter() - started) / (rounds * len(tokens)) * 1e6
    return {
        "method": "skill_fabric.load and on_demand_skill on a private consolidated copy of the shared policy",
        "policy_rows": len(data["skills"]),
        "trigger_rows": sum("triggers" in row for row in data["skills"]),
        "cases": cases,
        "route_mean_ms": round(route_ms, 2),
        "prebuilt_lookup_mean_us": round(lookup_us, 2),
    }


def qualify():
    manifest = load_manifest()
    result = {"selection": selection_report(manifest)}
    with tempfile.TemporaryDirectory(prefix="f1-claude-intake-") as scratch:
        scratch = pathlib.Path(scratch)
        result["docs_drift"] = run_docs_drift(docs_fixture(scratch / "docs"))
        major = node_major()
        result["session_report"] = (run_session_report(sessions_fixture(scratch / "sessions"))
                                    if major and major >= 18 else {"skipped": "Node.js 18 or later is absent"})
        python = otel_python()
        if python:
            (scratch / "otel").mkdir()
            result["trace_check"] = run_trace_check(python, scratch / "otel")
        else:
            result["trace_check"] = {"skipped": "the hash-pinned OpenTelemetry SDK is not installed"}
        environment = {"python": platform.python_version(), "node_major": major,
                       "otel": otel_versions(python) if python else {}}
    return manifest, result, environment


def evidence(manifest, result, environment):
    trace = dict(result["trace_check"])
    if "pass_case" in trace:
        trace["pass_case"] = dict(trace["pass_case"], spans=[list(pair) for pair in trace["pass_case"]["spans"]])
    reviewed = manifest["reviewed"]
    return {
        "schema": "gaie.f1.claude-intake-evidence.v1",
        "base_revision": manifest["base"]["revision"],
        "scope": "Claude-lane intake batch 1, qualified locally on synthetic data. No model call, no network, no live session.",
        "sources": source_files(),
        "environment": environment,
        "acceptance": {"docs_drift": result["docs_drift"], "session_report": result["session_report"],
                       "trace_check": trace},
        "selection": result["selection"],
        "counts": {
            "reviewed": len(reviewed),
            "independently_checked": sum(row["independent_check"] != "not-run" for row in reviewed),
            "claude_lane_skills_staged": len(manifest["proposed_skill_rows"]),
            "claude_lane_tools_staged": sum(row["kind"] == "tool" for row in manifest["shared_intake"]),
            "installed": {"claude": "staged under intake/claude; not in the shared index until Codex consolidates",
                          "codex": 0},
            "counted_as_ready": False,
        },
        "not_proven": [
            "Selection inside a fresh native Claude or Codex session: the rows are staged, not in skill-fabric.json.",
            "Any model behaviour: no model was called.",
            "Production telemetry delivery or real transcripts: all inputs are synthetic.",
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write docs/evidence/f1-claude-intake.json")
    args = parser.parse_args(argv)
    manifest, result, environment = qualify()
    data = evidence(manifest, result, environment)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    failed, skipped = check_results(result)
    for name in failed:
        print(f"qualify: {name} did not give the expected result", file=sys.stderr)
    for name in skipped:
        print(f"qualify: {name} was skipped: {result[name]['skipped']}", file=sys.stderr)
    if args.write and not failed and not skipped:
        EVIDENCE.write_text(text, encoding="utf-8")
    elif args.write:
        print(f"qualify: {EVIDENCE.relative_to(ROOT)} was not written", file=sys.stderr)
    print(text, end="")
    return 1 if failed or (args.write and skipped) else 0


def check_results(result):
    """Return (failed, skipped) check names. A skipped check has a {"skipped": reason} result."""
    expected = {
        "docs_drift": lambda r: r["findings"] == DOCS_EXPECTED and not r["env_value_printed"],
        "selection": lambda r: all(case["selected"] == case["expected"] for case in r["cases"]),
        "session_report": lambda r: r == SESSION_EXPECTED,
        "trace_check": lambda r: r == OTEL_EXPECTED,
    }
    failed, skipped = [], []
    for name, passes in expected.items():
        if set(result[name]) == {"skipped"}:
            skipped.append(name)
        elif not passes(result[name]):
            failed.append(name)
    return failed, skipped


if __name__ == "__main__":
    sys.exit(main())
