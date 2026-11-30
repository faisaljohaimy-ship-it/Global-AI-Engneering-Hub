"""Run the reviewed synthetic engineering fixture under Hub task coordination.

SPDX-License-Identifier: MIT
"""
import argparse
import hashlib
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import tempfile

from . import orchestration

ROOT = pathlib.Path(__file__).resolve().parents[1]
DESCRIPTOR = ROOT / "integrations/engineering-mock.json"
ROLE_BINDINGS = {
    "architecture": ("chief-engineering-architect", "architecture"),
    "development": ("master-build-engine-engineer", "development"),
    "ai-integration": ("control-plane-integration-engineer", "research"),
    "database": ("persistent-memory-engineer", "database"),
    "security": ("enterprise-security-privacy-engineer", "security"),
    "qa": ("testing-self-healing-engineer", "testing"),
    "devops": ("github-integration-release-engineer", "devops"),
}
SCENARIOS = {"concurrency": "scripts/verify-concurrency.mjs", "demo": "scripts/demo.mjs"}
DEMO_TASKS = frozenset({"design", "model", "schema", "implementation", "defensive-review", "acceptance", "rollout"})
FIXTURE_FILES = frozenset({*(f"agents/{role}.json" for role in ROLE_BINDINGS), *SCENARIOS.values(),
                           "src/adapters.mjs", "src/orchestrator.mjs", "test/mock-services.mjs"})
MAX_FIXTURE_FILE = 65536
OWNER = {"id": "mock-bridge", "role": "orchestrator", "engine": "codex"}


class BridgeError(ValueError):
    """The requested fixture or its execution evidence is invalid."""


def load_manifest():
    descriptor = orchestration.load_json(DESCRIPTOR.read_bytes())
    if (not isinstance(descriptor, dict)
            or set(descriptor) != {"schema_version", "id", "mode", "activation",
                                   "minimum_node_major", "roles", "files"}
            or type(descriptor["schema_version"]) is not int
            or (descriptor["schema_version"], descriptor["id"], descriptor["mode"],
                descriptor["activation"], descriptor["minimum_node_major"]) != (
                1, "engineering-mock-bridge", "mock", "disabled", 24)):
        raise BridgeError("Invalid bridge descriptor")
    roles, files = descriptor.get("roles", {}), descriptor.get("files", {})
    registry = orchestration.load_json((ROOT / "governance/agent-roles.json").read_bytes())
    specialists = {role["id"] for role in registry["roles"]}
    expected = {role: {"specialist": specialist, "coordination": coordination}
                for role, (specialist, coordination) in ROLE_BINDINGS.items()}
    if (roles != expected or any(specialist not in specialists or coordination not in orchestration.ROLES
                                 for specialist, coordination in ROLE_BINDINGS.values())):
        raise BridgeError("Invalid role mapping")
    if (not isinstance(files, dict) or set(files) != FIXTURE_FILES
            or any(not isinstance(pin, str) or not orchestration.DIGEST.fullmatch(pin) for pin in files.values())):
        raise BridgeError("Invalid fixture pins")
    return descriptor


def _private_directory(value, label):
    path = pathlib.Path(value)
    if not path.is_absolute() or ".." in path.parts or path == pathlib.Path(path.anchor):
        raise BridgeError(f"{label} must be an absolute private directory")
    for ancestor in (path, *path.parents):
        marker = ancestor / ".git"
        if ancestor.is_symlink() or marker.is_symlink() or marker.is_file() or (marker / "HEAD").exists():
            raise BridgeError(f"{label} must be outside Git with no symlink components")
    try:
        info = path.stat()
    except OSError:
        raise BridgeError(f"{label} must already exist") from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise BridgeError(f"{label} must be an owner-only directory (mode 0700)")
    return path


def _read_fixture(runtime, pins):
    files = {}
    for name, expected in pins.items():
        path = runtime / name
        if path.parent.is_symlink():
            raise BridgeError(f"Fixture symlink refused: {name}")
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
            with os.fdopen(fd, "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise BridgeError(f"Fixture must be a regular file: {name}")
                data = stream.read(MAX_FIXTURE_FILE + 1)
        except OSError:
            raise BridgeError(f"Fixture file unavailable: {name}") from None
        if len(data) > MAX_FIXTURE_FILE or hashlib.sha256(data).hexdigest() != expected:
            raise BridgeError(f"Fixture digest mismatch: {name}")
        files[name] = data
    for role in ROLE_BINDINGS:
        if orchestration.load_json(files[f"agents/{role}.json"]).get("id") != role:
            raise BridgeError("Fixture role ID mismatch")
    return files


def _count(result, key, count):
    return type(result.get(key)) is int and result[key] == count


def verify_fixture(scenario, result, roles):
    """Validate the pinned fixture's JSON results before any task is submitted."""
    if not isinstance(result, dict):
        raise BridgeError("Malformed fixture result")
    if scenario == "concurrency":
        count = len(roles)
        if (result.get("mode") == "mock" and result.get("roles") == dict.fromkeys(roles, "succeeded")
                and all(_count(result, key, expected) for key, expected in {
                    "mockToolInvocations": count, "peakConcurrentMockToolInvocations": count,
                    "modelInvocations": 0, "liveCorporateConnections": 0,
                }.items())):
            return result
    elif scenario == "demo":
        tasks = result.get("tasks")
        if (isinstance(tasks, dict) and set(tasks) == DEMO_TASKS
                and all(isinstance(row, dict) and row.get("status") == "succeeded"
                        and _count(row, "attempts", 2 if task == "implementation" else 1)
                        for task, row in tasks.items())
                and all(_count(result, key, expected) for key, expected in {
                    "discoveredTools": len(roles), "peakParallelToolCalls": 3, "handoffs": 4,
                    "toolCallsBeforeResume": 8, "newToolCallsOnResume": 0,
                }.items())):
            return result
    raise BridgeError(f"Invalid {scenario} fixture evidence")


def _node_version(node, sandbox, env, minimum):
    try:
        call = subprocess.run([node, "--version"], cwd=sandbox, env=env, check=True,
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        raise BridgeError("Cannot determine Node.js version") from None
    version = call.stdout.strip()
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", version) or int(version[1:].split(".")[0]) < minimum:
        raise BridgeError(f"Node.js >= {minimum} is required")
    return version


def _execute(scenario, node, sandbox, env, roles):
    # Node's permission model disables fsync. Run only pinned, reviewed fixture bytes;
    # the checkpoint durability path stays intact. The fixture permits loopback only.
    command = [node, SCENARIOS[scenario]]
    try:
        call = subprocess.run(command, cwd=sandbox, env=env, check=True, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        raise BridgeError(f"{scenario} fixture subprocess did not complete successfully") from None
    if len(call.stdout) > 16384:
        raise BridgeError("Oversized fixture evidence")
    try:
        result = orchestration.load_json(call.stdout)
    except (ValueError, UnicodeError):
        raise BridgeError("Malformed fixture JSON") from None
    return verify_fixture(scenario, result, roles)


def run(runtime, state_dir):
    descriptor = load_manifest()
    runtime = _private_directory(runtime, "Runtime")
    state_dir = _private_directory(state_dir, "State")
    if runtime == state_dir or runtime in state_dir.parents or state_dir in runtime.parents:
        raise BridgeError("Runtime and state must be separate directory trees")
    files = _read_fixture(runtime, descriptor["files"])
    node = shutil.which("node")
    if not node:
        raise BridgeError("Node.js is required")
    run_dir = pathlib.Path(tempfile.mkdtemp(prefix="run-", dir=state_dir))
    store = orchestration.TaskStore(run_dir / "coordination")
    roles = descriptor["roles"]
    claimed = {}
    for role, binding in roles.items():
        actor = {"id": binding["specialist"], "role": binding["coordination"], "engine": "codex"}
        task = store.create_task({"id": role, "project": "engineering-mock", "branch": f"codex/mock-{role}",
                                  "paths": [f"agents/{role}.json"], "title": f"Synthetic review: {role}",
                                  "role": actor["role"], "engine": actor["engine"], "priority": 1},
                                 OWNER, store.snapshot()["revision"])
        routed = store.route(actor)
        if routed is None or routed["id"] != role:
            raise BridgeError("Hub did not route the expected role")
        claimed[role] = (actor, store.claim(role, actor, task["version"], ttl=120))
    try:
        # Use sealed bytes in a disposable, private copy. Never execute a caller's directory in place.
        with tempfile.TemporaryDirectory(prefix="fixture-", dir=run_dir) as path:
            sandbox = pathlib.Path(path)
            for name, data in files.items():
                target = sandbox / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            env = {"PATH": os.defpath, "HOME": path, "TMPDIR": path, "XDG_CONFIG_HOME": path,
                   "XDG_CACHE_HOME": path, "ENGINEERING_MODE": "mock", "LANG": "C.UTF-8"}
            node = str(pathlib.Path(node).resolve())
            version = _node_version(node, sandbox, env, descriptor["minimum_node_major"])
            concurrency = _execute("concurrency", node, sandbox, env, roles)
            demo = _execute("demo", node, sandbox, env, roles)
    except BridgeError as error:
        failure = [{"kind": "fixture-failure", "sha256": orchestration.sha(str(error))}]
        for role, (actor, task) in claimed.items():
            store.fail(role, actor, task["version"], task["lease"]["id"], failure)
        store.checkpoint(run_dir / "checkpoint.json")
        raise
    evidence = {
        "status": "HUB_MOCK_VERIFIED", "mode": "mock", "activation": "disabled", "node": version,
        "coordination_status": "submitted-for-review",
        "peak_concurrency": concurrency["peakConcurrentMockToolInvocations"],
        "model_invocations": concurrency["modelInvocations"],
        "corporate_connections": concurrency["liveCorporateConnections"],
        "handoffs": demo["handoffs"], "new_tool_calls_on_resume": demo["newToolCallsOnResume"],
        "fixture_sha256": orchestration.sha(descriptor["files"]),
        "roles": {key: {**binding, "status": concurrency["roles"][key]} for key, binding in roles.items()},
    }
    receipts = [{"kind": "mock-evidence", "sha256": orchestration.sha(evidence)}]
    (run_dir / "evidence.json").write_bytes(orchestration.canonical(evidence))
    for role, (actor, task) in claimed.items():
        store.submit(role, actor, task["version"], task["lease"]["id"], receipts)
    checkpoint = store.checkpoint(run_dir / "checkpoint.json")
    return {**evidence, "checkpoint_sha256": checkpoint["state_sha256"], "run": run_dir.name}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runtime", required=True, type=pathlib.Path)
    parser.add_argument("--state-dir", required=True, type=pathlib.Path)
    args = parser.parse_args(argv)
    try:
        result = run(args.runtime, args.state_dir)
    except (OSError, ValueError) as error:
        print(json.dumps({"status": "failed", "error": str(error)}))
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
