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

    def test_a_released_claim_never_hands_its_token_out_again(self):
        first = self.claim(task())
        released = self.move(first, "queued")
        second = self.claim(released, now=300, holder="codex-1")
        self.assertGreater(second["fencingToken"], first["fencingToken"])
        with self.assertRaises(ContractError):
            contract.transition(second, "running", token=first["fencingToken"], now_ms=400, holder="codex-1")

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

    def test_evidence_belongs_to_the_attempt_that_completes(self):
        """Review of #87: a later attempt could complete on an earlier attempt's receipts."""
        receipt = [{"kind": "tests", "sha256": DIGEST}]
        with self.assertRaises(ContractError):
            contract.validate_task(task(evidence=receipt))
        with self.assertRaises(ContractError):
            contract.transition(task(), "claimed", token=0, now_ms=100, holder="claude-1", lease_ms=1000,
                                evidence=receipt)
        record = self.move(self.move(self.claim(task()), "running", evidence=receipt), "retry_wait")
        self.assertEqual(record["evidence"], [])
        record = self.move(self.move(self.claim(contract.transition(record, "queued", token=1, now_ms=300),
                                                now=400), "running", now=500), "verifying", now=500)
        with self.assertRaises(ContractError):
            self.move(record, "completed", now=500)
        expired = contract.expire(self.move(self.claim(task()), "running", evidence=receipt), now_ms=5000)
        self.assertEqual((expired["state"], expired["evidence"]), ("retry_wait", []))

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


def own(task_id, **changes):
    """A task on its own branch and in its own worktree."""
    return task(**{"taskId": task_id, "branch": f"claude/{task_id}", "worktree": f"/srv/work/{task_id}", **changes})


class GraphTests(unittest.TestCase):
    def test_order_and_conflicts(self):
        records = [
            own("c", dependencies=["a", "b"], allowedPaths=["docs"]),
            own("b", allowedPaths=["engineering_os/fiqr/qubo.py"]),
            own("a", allowedPaths=["engineering_os/fiqr"]),
            own("d", repository="Example-Org/example-repo", allowedPaths=["docs/fiqr/README.md"]),
            own("e", repository="other/repo", allowedPaths=["engineering_os/fiqr"]),
        ]
        graph = contract.validate_graph(records)
        self.assertEqual(graph["order"], ["a", "b", "c", "d", "e"])  # smallest id first among ready tasks
        self.assertEqual(graph["conflicts"], [["a", "b"], ["c", "d"]])

    def test_a_shared_branch_worktree_or_file_spelling_conflicts(self):
        """Review of #87: disjoint scopes on one branch or in one worktree cannot run at once, and
        case- or Unicode-form variants name one file on APFS and NTFS."""
        cases = {
            "same branch": (own("a", allowedPaths=["docs"]), own("b", allowedPaths=["src"], branch="claude/a")),
            "same worktree": (own("a", allowedPaths=["docs"]),
                              own("b", allowedPaths=["src"], repository="other/repo", worktree="/srv/work/a")),
            "case": (own("a", allowedPaths=["Docs/Guide.md"]), own("b", allowedPaths=["docs/guide.md"])),
            "unicode form": (own("a", allowedPaths=["docs/caf\u00e9.md"]), own("b", allowedPaths=["docs/cafe\u0301.md"])),
        }
        for name, records in cases.items():
            with self.subTest(name):
                self.assertEqual(contract.validate_graph(list(records))["conflicts"], [["a", "b"]])
        apart = [own("a", allowedPaths=["docs"]), own("b", allowedPaths=["src"])]
        self.assertEqual(contract.validate_graph(apart)["conflicts"], [])

    def test_a_git_folder_is_refused_in_any_spelling(self):
        """Review of #87: `.GIT`, `.git.` or `.git::$DATA` are the repository's .git folder on some file systems."""
        # Review of #87: Windows also reads the short name GIT~1, and HFS+ ignores some code points.
        for paths in ([".GIT/hooks"], ["src/.Git/config"], [".git./hooks"], ["a/.git /x"], [".git::$DATA"],
                      ["GIT~1/config"], ["src/git~1"], [".g\u200cit/hooks"], ["\ufeff.git/config"],
                      [".gi\u206ft/x"], [".git\u202e/x"]):
            with self.subTest(paths=paths), self.assertRaises(ContractError):
                contract.validate_task(task(allowedPaths=paths))
        for worktree in ("/srv/work/.GIT/x", "/srv/.git./w", "/srv/GIT~1/w", "/srv/.\u200dgit/w"):
            with self.subTest(worktree=worktree), self.assertRaises(ContractError):
                contract.validate_task(task(worktree=worktree))
        self.assertEqual(contract.validate_task(task(allowedPaths=[".github/workflows", ".gitignore", "git~2"]))
                         ["allowedPaths"], [".github/workflows", ".gitignore", "git~2"])

    def test_cycles_unknown_and_duplicate_ids_are_refused(self):
        with self.assertRaisesRegex(ContractError, "cycle"):
            contract.validate_graph([task(taskId="a", dependencies=["b"]), task(taskId="b", dependencies=["a"])])
        with self.assertRaisesRegex(ContractError, "unknown"):
            contract.validate_graph([task(taskId="a", dependencies=["z"])])
        with self.assertRaisesRegex(ContractError, "duplicate"):
            contract.validate_graph([task(taskId="a"), task(taskId="a")])
        with self.assertRaises(ContractError):
            contract.validate_graph([])


class PlanTests(unittest.TestCase):
    """Review of #87: `check` only knows the conflicts `from_tasks` hands it, so the translation needs its own tests."""

    def plan(self, records, capacity):
        from engineering_os.fiqr import schedule
        problem = schedule.from_tasks(records, capacity)
        return problem, schedule.solve_greedy(problem)

    def test_conflicting_tasks_never_overlap_even_with_free_capacity(self):
        from engineering_os.fiqr import schedule
        cases = {
            "nested paths": [own("a", allowedPaths=["engineering_os/fiqr"]),
                             own("b", allowedPaths=["engineering_os/fiqr/qubo.py"])],
            "one branch": [own("a", allowedPaths=["docs"]), own("b", allowedPaths=["src"], branch="claude/a")],
            "one worktree": [own("a", allowedPaths=["docs"]), own("b", allowedPaths=["src"], worktree="/srv/work/a")],
        }
        for name, records in cases.items():
            with self.subTest(name):
                problem, result = self.plan(records, {"claude-code": 2})
                self.assertEqual(result["status"], "feasible")
                first, second = sorted(result["plan"].values(), key=lambda row: row["start"])
                self.assertGreaterEqual(second["start"], first["start"] + 10)
                together = {"a": {"engine": "claude-code", "start": 0}, "b": {"engine": "claude-code", "start": 0}}
                self.assertFalse(schedule.check(problem, together)["feasible"])
        apart = [own("a", allowedPaths=["docs"]), own("b", allowedPaths=["src"])]
        _, result = self.plan(apart, {"claude-code": 2})
        self.assertEqual({row["start"] for row in result["plan"].values()}, {0})

    def test_a_dependency_on_work_that_will_not_complete_is_refused(self):
        from engineering_os.fiqr import schedule
        for state, extra in (("failed", {"attempt": 1}), ("cancelled", {})):
            with self.subTest(state):
                records = [own("c", state=state, **extra), own("d", dependencies=["c"], allowedPaths=["docs"])]
                with self.assertRaisesRegex(schedule.ScheduleError, "will not complete"):
                    schedule.from_tasks(records, {"claude-code": 1})
        done = [own("c", state="completed", attempt=1, evidence=[{"kind": "tests", "sha256": "b" * 64}]),
                own("d", dependencies=["c"], allowedPaths=["docs"])]
        _, result = self.plan(done, {"claude-code": 1})
        self.assertEqual(set(result["plan"]), {"d"})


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

    def test_a_cost_is_read_as_the_decimal_it_prints_as(self):
        class Money(float):
            def __repr__(self):
                return "Money(...)"

        self.assertEqual(contract.validate_task(task(maxCostUsd=Money(0.5)))["maxCostUsd"], 0.5)
        with self.assertRaisesRegex(ContractError, "6 decimals"):
            contract.validate_task(task(maxCostUsd=Money(0.1234567)))

    def test_validate_and_plan_apply_one_cost_rule(self):
        """Review of #87: validate-task accepted a cost with seven decimals that plan then refused."""
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "tasks.json"
            for cost, code in ((0.123456, 0), (2500, 0), (0.1234567, 2), (1e-10, 2)):
                path.write_text(json.dumps([task(maxCostUsd=cost)]))
                for command in (["validate-task", str(path)], ["plan", str(path), "--capacity", "claude-code=1"]):
                    with self.subTest(cost=cost, command=command[0]):
                        done = self.run_cli(*command)
                        self.assertEqual(done.returncode, code, done.stderr)
                        if code:
                            self.assertIn("6 decimals", done.stderr)


if __name__ == "__main__":
    unittest.main()
