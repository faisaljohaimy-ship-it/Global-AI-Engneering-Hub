import copy
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

from engineering_os.fiqr import contract
from engineering_os.fiqr.contract import ContractError

ROOT = pathlib.Path(__file__).resolve().parents[1]
SHA = "a" * 40
DIGEST = "b" * 64


def task(**changes):
    record = {
        "schema": contract.SCHEMA,
        "taskId": "fiqr-001",
        "repository": "https://github.com/example-org/example-repo.git",
        "baseSha": SHA,
        "branch": "claude/fiqr-slice",
        "worktree": "/srv/work/fiqr-001",
        "allowedPaths": ["engineering_os/fiqr", "tests/test_fiqr_contract.py"],
        "dependencies": [],
        "objective": "Add the FIQR contract.",
        "engine": "claude-code",
        "state": "queued",
        "fencingToken": 0,
        "attempt": 0,
        "maxAttempts": 3,
        "maxRuntimeMs": 600_000,
        "maxCostUsd": 0,
        "acceptance": ["contract tests pass"],
        "evidence": [],
    }
    for key, value in changes.items():
        if value is KeyError:
            record.pop(key, None)
        else:
            record[key] = value
    return record


class TaskRecordTests(unittest.TestCase):
    def test_a_valid_task_is_normalised(self):
        result = contract.validate_task(task(allowedPaths=["tests/x.py", "engineering_os/fiqr/"]))
        self.assertEqual(result["repository"], "example-org/example-repo")
        self.assertEqual(result["allowedPaths"], ["engineering_os/fiqr", "tests/x.py"])
        self.assertNotIn("lease", result)

    def test_the_input_is_never_changed(self):
        record = task()
        before = copy.deepcopy(record)
        contract.validate_task(record)
        contract.transition(record, "claimed", token=0, now_ms=10, holder="claude-1", lease_ms=1000)
        self.assertEqual(record, before)

    def test_every_malformed_field_is_refused(self):
        cases = {
            "unknown field": task(extra=1),
            "missing field": task(objective=KeyError),
            "schema": task(schema="fiqr.task/0.9"),
            "state": task(state="paused"),
            "engine": task(engine="gpt"),
            "engine and branch disagree": task(engine="codex"),
            "main branch": task(branch="main"),
            "unsafe branch": task(branch="claude/../main"),
            "repository": task(repository="https://gitlab.com/o/r"),
            "repository traversal": task(repository="o/.."),
            "short sha": task(baseSha="abc123"),
            "uppercase sha": task(baseSha="A" * 40),
            "relative worktree": task(worktree="srv/work"),
            "root worktree": task(worktree="/"),
            "dotted worktree": task(worktree="/srv/../etc"),
            "git worktree": task(worktree="/srv/repo/.git/x"),
            "trailing slash": task(worktree="/srv/work/"),
            "parent path": task(allowedPaths=["../outside"]),
            "git path": task(allowedPaths=[".git/config"]),
            "absolute path": task(allowedPaths=["/etc/passwd"]),
            "glob path": task(allowedPaths=["src/*"]),
            "empty paths": task(allowedPaths=[]),
            "duplicate paths": task(allowedPaths=["a", "a/"]),
            "self dependency": task(dependencies=["fiqr-001"]),
            "duplicate dependency": task(dependencies=["x", "x"]),
            "nan cost": task(maxCostUsd=float("nan")),
            "infinite cost": task(maxCostUsd=float("inf")),
            "negative cost": task(maxCostUsd=-1),
            "boolean cost": task(maxCostUsd=True),
            "string runtime": task(maxRuntimeMs="600000"),
            "zero runtime": task(maxRuntimeMs=0),
            "attempt over max": task(attempt=4),
            "boolean token": task(fencingToken=True),
            "empty acceptance": task(acceptance=[]),
            "duplicate acceptance": task(acceptance=["a", "a"]),
            "secret objective": task(objective="use ghp_" + "A" * 36),
            "control characters": task(objective="line\nbreak"),
            "payload evidence": task(evidence=[{"kind": "log", "text": "..."}]),
            "lease when queued": task(lease={"holder": "x", "expiresAt": 5}),
            "claimed without lease": task(state="claimed"),
            "completed without evidence": task(state="completed"),
        }
        for name, record in cases.items():
            with self.subTest(name):
                with self.assertRaises(ContractError):
                    contract.validate_task(record)

    def test_allowed_roots_contain_the_worktree_by_path_component(self):
        contract.validate_task(task(), allowed_roots=["/srv/work"])
        for roots in (["/srv/wor"], ["/srv/work/fiqr-001/x"], []):
            with self.subTest(roots=roots):
                with self.assertRaises(ContractError):
                    contract.validate_task(task(), allowed_roots=roots)
        with self.assertRaises(ContractError):
            contract.validate_task(task(worktree="/srv/work-evil/x"), allowed_roots=["/srv/work"])

    def test_codex_tasks_work_on_codex_branches(self):
        self.assertEqual(contract.validate_task(task(engine="codex", branch="codex/fiqr"))["engine"], "codex")


def walk(record, *steps):
    for step in steps:
        record = step(record)
    return record


class TransitionTests(unittest.TestCase):
    def claim(self, record, now=100, holder="claude-1"):
        return contract.transition(record, "claimed", token=record["fencingToken"], now_ms=now,
                                   holder=holder, lease_ms=1000)

    def move(self, record, state, now=200, holder="claude-1", **extra):
        return contract.transition(record, state, token=record["fencingToken"], now_ms=now, holder=holder, **extra)

    def test_the_whole_path_to_completion(self):
        record = self.claim(task())
        self.assertEqual((record["state"], record["fencingToken"]), ("claimed", 1))
        self.assertEqual(record["lease"], {"holder": "claude-1", "expiresAt": 1100})
        record = self.move(record, "running")
        record = self.move(record, "verifying")
        with self.assertRaises(ContractError):
            self.move(record, "completed")
        record = self.move(record, "completed", evidence=[{"kind": "tests", "sha256": DIGEST}])
        self.assertEqual(record["state"], "completed")
        self.assertNotIn("lease", record)
        for state in contract.STATES:
            with self.assertRaises(ContractError):
                contract.transition(record, state, token=record["fencingToken"], now_ms=300)

    def test_a_stale_token_or_another_holder_is_refused(self):
        record = self.claim(task())
        with self.assertRaises(ContractError):
            contract.transition(record, "running", token=0, now_ms=200, holder="claude-1")
        with self.assertRaises(ContractError):
            self.move(record, "running", holder="codex-1")
        with self.assertRaises(ContractError):
            contract.transition(task(), "claimed", token=5, now_ms=1, holder="x", lease_ms=10)

    def test_illegal_transitions_are_refused(self):
        with self.assertRaises(ContractError):
            contract.transition(task(), "running", token=0, now_ms=1)
        with self.assertRaises(ContractError):
            contract.transition(task(), "completed", token=0, now_ms=1)
        with self.assertRaises(ContractError):
            contract.transition(task(), "warp", token=0, now_ms=1)

    def test_a_claim_waits_for_its_dependencies(self):
        record = task(dependencies=["fiqr-000"])
        with self.assertRaises(ContractError):
            self.claim(record)
        claimed = contract.transition(record, "claimed", token=0, now_ms=1, holder="h", lease_ms=10,
                                      done=frozenset({"fiqr-000"}))
        self.assertEqual(claimed["state"], "claimed")

    def test_an_expired_lease_fences_out_its_holder(self):
        record = self.move(self.claim(task()), "running")
        with self.assertRaises(ContractError):
            self.move(record, "verifying", now=1100)
        self.assertIs(contract.stale(record, 1099), False)
        expired = contract.expire(record, now_ms=1100)
        self.assertEqual((expired["state"], expired["attempt"], expired["fencingToken"]), ("retry_wait", 1, 2))
        with self.assertRaises(ContractError):
            contract.transition(expired, "queued", token=1, now_ms=1200)
        again = contract.transition(expired, "queued", token=2, now_ms=1200)
        self.assertEqual(self.claim(again, now=1300)["fencingToken"], 3)
        self.assertEqual(contract.expire(task(), now_ms=10**9), contract.validate_task(task()))

    def test_retries_run_out(self):
        record = self.move(self.claim(task(maxAttempts=1)), "running")
        with self.assertRaises(ContractError):
            self.move(record, "retry_wait")
        self.assertEqual(contract.expire(record, now_ms=5000)["state"], "failed")

    def test_renew_extends_a_live_lease_only(self):
        record = self.claim(task())
        renewed = contract.renew(record, token=1, now_ms=500, holder="claude-1", lease_ms=2000)
        self.assertEqual(renewed["lease"]["expiresAt"], 2500)
        self.assertEqual(renewed["fencingToken"], 1)
        for kwargs in ({"token": 0, "holder": "claude-1", "now_ms": 500},
                       {"token": 1, "holder": "other", "now_ms": 500},
                       {"token": 1, "holder": "claude-1", "now_ms": 1100}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ContractError):
                    contract.renew(record, lease_ms=10, **kwargs)
        with self.assertRaises(ContractError):
            contract.renew(task(), token=0, now_ms=1, holder="x", lease_ms=10)


class GraphTests(unittest.TestCase):
    def test_order_and_conflicts(self):
        records = [
            task(taskId="c", dependencies=["a", "b"], allowedPaths=["docs"]),
            task(taskId="b", allowedPaths=["engineering_os/fiqr/qubo.py"]),
            task(taskId="a", allowedPaths=["engineering_os/fiqr"]),
            task(taskId="d", repository="Example-Org/example-repo", allowedPaths=["docs/fiqr/README.md"]),
            task(taskId="e", repository="other/repo", allowedPaths=["engineering_os/fiqr"]),
        ]
        graph = contract.validate_graph(records)
        self.assertEqual(graph["order"], ["a", "b", "c", "d", "e"])  # smallest id first among ready tasks
        self.assertEqual(graph["conflicts"], [["a", "b"], ["c", "d"]])

    def test_cycles_unknown_and_duplicate_ids_are_refused(self):
        with self.assertRaisesRegex(ContractError, "cycle"):
            contract.validate_graph([task(taskId="a", dependencies=["b"]), task(taskId="b", dependencies=["a"])])
        with self.assertRaisesRegex(ContractError, "unknown"):
            contract.validate_graph([task(taskId="a", dependencies=["z"])])
        with self.assertRaisesRegex(ContractError, "duplicate"):
            contract.validate_graph([task(taskId="a"), task(taskId="a")])
        with self.assertRaises(ContractError):
            contract.validate_graph([])


class CommandLineTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-B", "-m", "engineering_os.fiqr", *args], cwd=ROOT,
                              capture_output=True, text=True, timeout=120)

    def test_validate_and_plan(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "tasks.json"
            records = [task(taskId="a"), task(taskId="b", dependencies=["a"], allowedPaths=["docs"])]
            path.write_text(json.dumps(records))
            done = self.run_cli("validate-task", str(path), "--allowed-root", "/srv/work")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads(done.stdout)["graph"]["order"], ["a", "b"])
            plan = self.run_cli("plan", str(path), "--capacity", "claude-code=1")
            self.assertEqual(plan.returncode, 0, plan.stderr)
            result = json.loads(plan.stdout)
            self.assertEqual(result["plan"]["b"]["start"], result["plan"]["a"]["start"] + 10)
            self.assertIn("proposal only", result["note"])
            path.write_text(json.dumps(task(branch="main")))
            refused = self.run_cli("validate-task", str(path))
            self.assertEqual(refused.returncode, 2)
            self.assertIn("fiqr:", refused.stderr)
            path.write_text('{"a": 1, "a": 2}')
            self.assertEqual(self.run_cli("validate-task", str(path)).returncode, 2)


if __name__ == "__main__":
    unittest.main()
