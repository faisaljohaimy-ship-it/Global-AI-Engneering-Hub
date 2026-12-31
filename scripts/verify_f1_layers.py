#!/usr/bin/env python3
"""Run the official twenty-layer verifier once and retain its source-bound CI evidence.

This command never relaxes an isolation policy or substitutes a test result. Its
observer copies the runner's original JSON before the temporary workspace is
removed, because layer receipts retain only scenario-bound case names.
"""

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import traceback


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engineering_os import governor, layers  # noqa: E402


SCENARIO_A = "tests/test_build_engine_e2e.py"
CROSS_SUITE = "tests/test_f5_fixes_2_cross_suite.py"
GOVERNOR_NODE = "tests/test_isolation_fixes_governor.py"
REQUIRED_CASES = {
    SCENARIO_A: (
        "ScenarioATests.test_1_build_passes_every_generated_suite",
        "ScenarioATests.test_2_factory_accepts_the_receipts",
        "ScenarioATests.test_3_application_runs_without_the_hub",
        "ScenarioATests.test_4_server_serves_the_bilingual_app_without_the_hub",
    ),
    CROSS_SUITE: (
        "CrossSuiteSandboxTests.test_code_the_sandboxed_suite_plants_never_runs_on_the_host",
    ),
    GOVERNOR_NODE: (
        "StrictProgramTests.test_node_installed_outside_system_directories_runs",
    ),
}


def now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def source_revision():
    result = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
                             "-C", str(ROOT), "rev-parse", "HEAD", "HEAD^{tree}"],
                            check=True, capture_output=True, text=True, timeout=30)
    return tuple(result.stdout.splitlines())


def source_is_clean():
    result = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
                             "-C", str(ROOT), "status", "--porcelain", "--untracked-files=normal"],
                            check=True, capture_output=True, text=True, timeout=30)
    return not result.stdout


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def manifest(evidence):
    files = {}
    for path in sorted(evidence.rglob("*")):
        if path.is_file() and not path.is_symlink() and path.name != "SHA256SUMS.json":
            files[path.relative_to(evidence).as_posix()] = digest(path.read_bytes())
    write_json(evidence / "SHA256SUMS.json", files)


class RunObserver:
    """Save original return values and runner JSON; never alter argv or outcomes."""

    def __init__(self, evidence):
        self.directory = evidence / "subprocesses"
        self.directory.mkdir(mode=0o700)
        self.original = layers._run
        self.entries = []
        self.case_runs = {}
        self.skip_reasons = {}

    def __call__(self, *args, **kwargs):
        argv = args[0] if args else kwargs["argv"]
        number = len(self.entries) + 1
        entry = {"sequence": number, "argv_sha256": digest(json.dumps(argv).encode()), "at": now()}
        self.entries.append(entry)
        try:
            result = self.original(*args, **kwargs)
        except BaseException as exc:
            entry["exception"] = f"{type(exc).__name__}: {exc}"
            write_json(self.directory / f"{number:03d}-run.json", entry)
            raise
        code, output, elapsed, timed_out, isolation = result
        entry.update(returncode=code, duration_ms=elapsed, timed_out=timed_out, isolation=isolation,
                     log=f"{number:03d}.log", log_scope="original governor bounded output")
        (self.directory / entry["log"]).write_text(output, encoding="utf-8")
        if "-c" in argv:
            position = argv.index("-c") + 1
            program = argv[position]
            if program in (layers._UNITTEST, layers._PINNED_UNITTEST, layers._PROBE):
                out = Path(argv[position + 2])
                if out.is_file() and not out.is_symlink():
                    raw = out.read_bytes()
                    entry["result"] = f"{number:03d}-result.json"
                    (self.directory / entry["result"]).write_bytes(raw)
                    if program != layers._PROBE:
                        name = argv[position + 3]
                        test = f"tests/{name}.py"
                        entry["test"] = test
                        doc = json.loads(raw)
                        prefix = name + "."
                        self.case_runs[test] = {
                            key[len(prefix):]: value for key, value in doc.get("case_runs", {}).items()
                            if key.startswith(prefix)
                        }
                        self.skip_reasons[test] = doc.get("skip_reasons", [])
        elif argv[-1].endswith(".mjs"):
            entry["test"] = Path(argv[-1]).relative_to(ROOT).as_posix()
        write_json(self.directory / f"{number:03d}-run.json", entry)
        print(f"F1 subprocess {number}: {entry.get('test', 'interface probe')}: exit {code}", flush=True)
        return result


def preflight(evidence, metadata):
    probe = governor.isolation_probe()
    metadata["governor"] = probe
    write_json(evidence / "metadata.json", metadata)
    require(probe["tier"] == "full", "Host does not provide the governor full sandbox tier; no fallback is allowed")

    socket_path = evidence / "af-unix.sock"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            server.settimeout(5)
            server.bind(str(socket_path))
            server.listen(1)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(5)
                client.connect(str(socket_path))
                accepted, _ = server.accept()
                accepted.close()
        metadata["af_unix"] = "passed"
    finally:
        socket_path.unlink(missing_ok=True)

    found = shutil.which("node")
    require(found is not None, "Node is missing from PATH")
    node = str(Path(found).resolve(strict=True))
    metadata["node"] = {"path": node, "sha256": digest(Path(node).read_bytes())}
    write_json(evidence / "metadata.json", metadata)
    governor._trusted_source(node)
    with tempfile.TemporaryDirectory(prefix="node-preflight-", dir=evidence) as temporary:
        work = Path(temporary)
        (work / "home").mkdir(mode=0o700)
        (work / "tmp").mkdir(mode=0o700)
        result = layers._run([node, "--version"], root=ROOT, timeout=30, workspace=work,
                             read=[str(Path(node).parent)])
    code, output, _, timed_out, isolation = result
    metadata["node"].update(version=output.strip(), isolation=isolation)
    write_json(evidence / "metadata.json", metadata)
    require(code == 0 and not timed_out and isolation.get("sandboxed") is True
            and isolation.get("tier") == "full", "Trusted Node did not execute in the full governor sandbox")

    package = ROOT / "motion-library/verify/node_modules/playwright"
    script = """const p = require(process.argv[1]);
    (async () => { const browser = await p.chromium.launch({headless: true});
      console.log(JSON.stringify({playwright: require(process.argv[1] + '/package.json').version,
        chromium: browser.version()})); await browser.close();
    })().catch(error => {console.error(error); process.exitCode = 1;});"""
    # Browser caches are transient, including on preflight failure. Keep them outside the evidence root.
    with tempfile.TemporaryDirectory(prefix="browser-preflight-", dir=evidence.parent) as runtime:
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": runtime, "TMPDIR": runtime,
               "LANG": "C.UTF-8", "PLAYWRIGHT_BROWSERS_PATH": "0"}
        browser = subprocess.run([node, "-e", script, str(package)], env=env, cwd=runtime,
                                 capture_output=True, text=True, timeout=90)
    (evidence / "browser-preflight.log").write_text(browser.stdout + browser.stderr, encoding="utf-8")
    require(browser.returncode == 0, "The lockfile-installed Playwright Chromium runtime failed its launch preflight")
    metadata["browser"] = json.loads(browser.stdout)
    expected_version = json.loads((ROOT / "motion-library/verify/package.json").read_text())["devDependencies"]["playwright"]
    require(metadata["browser"]["playwright"] == expected_version, "Playwright differs from the pinned verifier dependency")
    write_json(evidence / "metadata.json", metadata)
    return node


def summarize(evidence, observer, verification):
    records = layers.load_layers(ROOT)
    expected_ids = set(layers.LAYER_IDS)
    require({record["id"] for record in records} == expected_ids and len(records) == 20,
            "Expected exactly the twenty official layer records")
    current = layers.status(state_dir=evidence / "layers", root=ROOT)
    write_json(evidence / "status.json", current)
    problems = []
    unique = {}
    for record in records:
        path = evidence / "layers" / f"{record['id']}.json"
        if not path.is_file() or path.is_symlink():
            problems.append(f"{record['id']}: missing regular receipt")
            continue
        receipt = json.loads(path.read_text())
        checked = layers.receipt_status(record, receipt, root=ROOT)
        if checked["status"] != "VERIFIED":
            problems.append(f"{record['id']}: {checked['status']}: {checked.get('reason')}")
        execution = receipt.get("execution", {})
        if execution.get("tier") != "full" or execution.get("model_calls") != 0 or execution.get("refused"):
            problems.append(f"{record['id']}: unexpected execution tier, model calls or refusal")
        for row in receipt["tests"]:
            comparable = {key: value for key, value in row.items() if key != "cases"}
            if row["path"] in unique and unique[row["path"]] != comparable:
                problems.append(f"Inconsistent duplicate test result: {row['path']}")
            unique[row["path"]] = comparable

    expected_files = {test for record in records for test in record["tests"]}
    if set(unique) != expected_files:
        problems.append("The deduplicated receipts do not cover exactly the declared test files")
    for path, row in unique.items():
        isolation = row.get("isolation") or {}
        if isolation.get("tier") != "full" or isolation.get("refused"):
            problems.append(f"{path}: full host isolation was unavailable or refused")
        if isolation.get("profile") == "process-only":
            if isolation.get("exception", {}).get("matched") is not True:
                problems.append(f"{path}: process-only execution lacks a matching reviewed exception")
        elif isolation.get("sandboxed") is not True:
            problems.append(f"{path}: sandbox was not established")
        if path.endswith(".mjs") and not (row["status"] == "passed" and row["ran"] > 0 and row["passed"] > 0):
            problems.append(f"{path}: Node test file did not run and pass")

    for test, names in REQUIRED_CASES.items():
        observed = observer.case_runs.get(test, {})
        for name in names:
            if observed.get(name) is not True:
                problems.append(f"Required real case did not pass: {test}:{name}")
        row = unique.get(test, {})
        if row.get("status") != "passed" or any(row.get(key, -1) != 0 for key in ("failed", "errors", "skipped")):
            problems.append(f"Required acceptance file did not pass without skips: {test}")
    if unique.get(SCENARIO_A, {}).get("ran") != 4 or unique.get(SCENARIO_A, {}).get("passed") != 4:
        problems.append("All four Scenario A acceptance methods must run and pass")

    methods = Counter()
    node_counts = Counter()
    skipped = []
    for path, row in sorted(unique.items()):
        if row["runner"] == "python-unittest":
            methods.update(row.get("method_counts", {}))
        else:
            node_counts.update({key: row[key] for key in ("ran", "passed", "failed", "skipped")})
        if row["skipped"]:
            skipped.append({"path": path, "skip_events": row["skipped"],
                            "skipped_methods": row.get("method_counts", {}).get("skipped"),
                            "reason": row.get("reason"),
                            "skip_reasons": observer.skip_reasons.get(path, []),
                            "cases_without_success": [name for name, passed in observer.case_runs.get(path, {}).items()
                                                      if passed is not True]})
    states = Counter(row["status"] for row in current)
    ok = verification.get("ok") is True and states.get("VERIFIED") == 20 and len(current) == 20 and not problems
    report = {"ok": ok, "scope": "the twenty official layers on this source and host",
              "layers": dict(states), "verified_percent": 100 * states.get("VERIFIED", 0) / 20,
              "unique_test_files": len(unique), "file_statuses": dict(Counter(row["status"] for row in unique.values())),
              "python_method_counts": dict(methods), "node_test_counts": dict(node_counts),
              "skip_events": sum(row["skipped"] for row in unique.values()), "skips": skipped,
              "skip_detail_note": "Python skip reasons come from unittest events. Counts of skipped methods and events"
                                  " can differ. False case_runs may also mean failure or expected failure."
                                  " Original runner logs and JSON retain those distinctions.",
              "required_cases": REQUIRED_CASES, "problems": problems}
    write_json(evidence / "unique-tests.json", list(unique.values()))
    write_json(evidence / "case-runs.json", observer.case_runs)
    write_json(evidence / "summary.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True, help="Fresh private evidence directory outside the checkout")
    parser.add_argument("--expected-sha", required=True, help="Exact forty-character PR head or dispatch commit SHA")
    args = parser.parse_args()
    os.umask(0o077)
    evidence = args.evidence.resolve()
    require(not evidence.is_relative_to(ROOT) and not ROOT.is_relative_to(evidence), "Evidence must be outside the checkout")
    evidence.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(not args.evidence.is_symlink() and evidence.stat().st_uid == os.geteuid()
            and evidence.stat().st_mode & 0o077 == 0, "Evidence must be a private directory owned by this user")
    require(not (evidence / "layers").exists(), "Refusing to reuse existing layer evidence")
    metadata = {"schema_version": 1, "started_at": now(), "expected_sha": args.expected_sha,
                "source_root": str(ROOT), "python": platform.python_version(), "platform": platform.platform(),
                "run_id": os.environ.get("GITHUB_RUN_ID"), "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
                "repository": os.environ.get("GITHUB_REPOSITORY"), "status": "RUNNING"}
    observer = None
    exit_code = 1
    write_json(evidence / "metadata.json", metadata)
    try:
        require(re.fullmatch(r"[0-9a-f]{40}", args.expected_sha) is not None, "An exact forty-character SHA is required")
        source_sha, source_tree = source_revision()
        metadata.update(source_sha=source_sha, source_tree=source_tree)
        write_json(evidence / "metadata.json", metadata)
        require(metadata["source_sha"] == args.expected_sha, "Checked out HEAD differs from the requested source SHA")
        require(source_is_clean(), "Source checkout must be clean before verification")
        node = preflight(evidence, metadata)
        observer = RunObserver(evidence)
        layers._run = observer
        try:
            verification = layers.verify(state_dir=evidence / "layers", root=ROOT, node=node)
        finally:
            layers._run = observer.original
        write_json(evidence / "verification.json", verification)
        require(source_revision() == (args.expected_sha, source_tree) and source_is_clean(),
                "Source checkout changed during verification")
        report = summarize(evidence, observer, verification)
        exit_code = 0 if report["ok"] else 1
        metadata["status"] = "PASSED" if report["ok"] else "FAILED"
        print(json.dumps(report, ensure_ascii=False, sort_keys=True), flush=True)
    except Exception as exc:
        metadata.update(status="FAILED", error=f"{type(exc).__name__}: {exc}")
        (evidence / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        print(metadata["error"], file=sys.stderr, flush=True)
    finally:
        if observer is not None:
            layers._run = observer.original
            write_json(evidence / "subprocess-index.json", observer.entries)
            write_json(evidence / "case-runs.json", observer.case_runs)
        metadata["finished_at"] = now()
        write_json(evidence / "metadata.json", metadata)
        manifest(evidence)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
