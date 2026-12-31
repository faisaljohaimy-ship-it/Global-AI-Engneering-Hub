import copy
import json
import pathlib
import random
import subprocess
import sys
import tempfile
import time
import unittest

from unittest import mock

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

    def test_a_renewal_never_shortens_a_lease(self):
        """Codex review of 09c9e17: a task claimed at 100 with a lease of 1000 and renewed at 200 with a
        lease of 10 expired at 210 instead of 1100, so it was stale at 300 with its first lease unspent."""
        record = self.claim(task())
        self.assertEqual(record["lease"]["expiresAt"], 1100)
        short = contract.renew(record, token=1, now_ms=200, holder="claude-1", lease_ms=10)
        self.assertEqual(short["lease"]["expiresAt"], 1100)
        self.assertFalse(contract.stale(short, 300))
        for lease, expires in ((899, 1100), (900, 1100), (901, 1101)):
            with self.subTest(lease=lease):
                renewed = contract.renew(record, token=1, now_ms=200, holder="claude-1", lease_ms=lease)
                self.assertEqual(renewed["lease"]["expiresAt"], expires)

    def test_an_attempt_at_its_limit_is_not_a_task(self):
        """Codex review of 09c9e17: attempts count from 0 and a retry is refused once attempt + 1 reaches
        maxAttempts, yet a queued record with attempt 1 of maxAttempts 1 passed and was claimed."""
        for attempt, limit in ((1, 1), (3, 3), (2, 1)):
            with self.subTest(attempt=attempt, limit=limit), self.assertRaisesRegex(ContractError, "attempt"):
                self.claim(task(attempt=attempt, maxAttempts=limit))
        for attempt, limit in ((0, 1), (2, 3)):
            with self.subTest(attempt=attempt, limit=limit):
                self.assertEqual(self.claim(task(attempt=attempt, maxAttempts=limit))["attempt"], attempt)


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



def pairwise_overlap(left, right):
    """The scope rule as stated, one pair of paths at a time: the reference `contract.Overlaps` must match."""
    for a in left:
        for b in right:
            pa, pb = contract._fold(a), contract._fold(b)
            if pa == pb or pa in pb.parents or pb in pa.parents:
                return True
    return False


class VerifyFixesContractTests(unittest.TestCase):
    """Verification of 5ab95bb: deep file scopes, and the sweep that replaced the parent sets."""

    @staticmethod
    def deep(task, index):
        """A valid path of 255 characters and about 125 parts."""
        body = "/".join("abcdefghijklmnopqrstuvwxyz"[(task + index + part) % 26] for part in range(200))
        return f"{task:04d}/{index:03d}/{body}"[:255].rstrip("/")

    def test_deep_paths_do_not_grow_memory_with_their_depth(self):
        """Each scope kept every parent of every path, so 1024 tasks of 200 deep paths took about 5.5 GB and 90 s."""
        import tracemalloc
        records = [own(f"t{n:04d}", allowedPaths=[self.deep(n, k) for k in range(200)]) for n in range(64)]
        self.assertEqual(len(pathlib.PurePosixPath(records[0]["allowedPaths"][0]).parts), 125)
        tracemalloc.start()
        try:
            started = time.perf_counter()
            graph = contract.validate_graph(records)
            elapsed = time.perf_counter() - started
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(graph["conflicts"], [])
        self.assertLess(peak, 48 * 2 ** 20)  # about 7 MB here; the parent sets needed about 350 MB
        self.assertLess(elapsed, 60)

    def test_only_a_path_that_could_spell_git_has_its_parts_checked(self):
        """Verification of 8daa53f: no test failed when the one-pass test before the part checks was removed."""
        paths = [self.deep(0, k) for k in range(20)] + ["docs/github/x", "src/gi.t/y"]
        with mock.patch.object(contract, "_is_git", wraps=contract._is_git) as check:
            self.assertEqual(len(contract._scope(paths)), len(paths))
            self.assertEqual(check.call_count, 0)
            self.assertEqual(contract._scope([".github/workflows/ci.yml"]), [".github/workflows/ci.yml"])
            self.assertEqual(check.call_count, 3)
            for spelled in ("a/.GIT/b", "a/.g\u200cit/b", "a/GIT~1", "a/.git::$DATA", "x/.git. /y"):
                with self.subTest(path=spelled), self.assertRaises(ContractError):
                    contract._scope([spelled])

    def test_a_name_that_extends_a_path_does_not_hide_the_paths_beneath_it(self):
        """`docs.md` and `docs-x` sort between `docs` and `docs/fiqr` when the separator is `/`."""
        for ids in (("a", "b", "c", "d"), ("d", "c", "b", "a")):
            records = [own(ids[0], allowedPaths=["docs"]), own(ids[1], allowedPaths=["docs.md"]),
                       own(ids[2], allowedPaths=["docs-x"]), own(ids[3], allowedPaths=["docs/fiqr"])]
            with self.subTest(ids=ids):
                self.assertEqual(contract.validate_graph(records)["conflicts"], [sorted([ids[0], ids[3]])])

    def test_every_task_on_a_path_conflicts_with_every_task_beneath_it(self):
        records = [own("a", allowedPaths=["docs"]), own("b", allowedPaths=["Docs"]),
                   own("c", allowedPaths=["docs/x"]), own("d", allowedPaths=["docs/x/y"]), own("e", allowedPaths=["src"])]
        expected = [[x, y] for x, y in (("a", "b"), ("a", "c"), ("a", "d"), ("b", "c"), ("b", "d"), ("c", "d"))]
        self.assertEqual(contract.validate_graph(records)["conflicts"], expected)
        moved = [dict(record, repository="example-org/other-repo") if record["taskId"] in "bd" else record
                 for record in records]
        self.assertEqual(contract.validate_graph(moved)["conflicts"], [["a", "c"], ["b", "d"]])

    def test_a_branch_name_conflicts_only_within_one_repository(self):
        """Verification of 8daa53f: no test had two repositories with one branch name, so comparing
        branches across repositories survived."""
        shared = dict(branch="claude/shared", allowedPaths=["docs"])
        apart = [own("a", **shared), own("b", repository="example-org/other-repo", **shared)]
        self.assertEqual(contract.validate_graph(apart)["conflicts"], [])
        together = [own("a", **shared), own("b", repository="Example-Org/Example-Repo", **shared)]
        self.assertEqual(contract.validate_graph(together)["conflicts"], [["a", "b"]])
        together[1]["allowedPaths"] = ["src"]
        self.assertEqual(contract.validate_graph(together)["conflicts"], [["a", "b"]])

    def test_the_sweep_matches_the_pairwise_rule_across_many_scopes(self):
        """Library callers (the scheduler's jobs) pass paths the contract never sees: NUL, `.`, roots, `//`."""
        rng = random.Random(5)
        parts = ["a", "A", "b", "docs", "docs.md", "a-b", "a\x00", "\x00\x00", "a\x00\x00b", "\x01", ".", "..",
                 "", "\u00df", "ss", "caf\u00e9", "cafe\u0301"]

        def path():
            return rng.choice(["", "", "", "/", "//", "///"]) + "/".join(
                rng.choice(parts) for _ in range(rng.randint(0, 4))) + rng.choice(["", "/"])
        seen = {True: 0, False: 0}
        for trial in range(1500):
            scopes = [[path() for _ in range(rng.randint(1, 4))] for _ in range(rng.randint(2, 7))]
            groups = [rng.choice("rs") for _ in scopes] if trial % 2 else None
            overlaps = contract.Overlaps(scopes, groups)
            for left in range(len(scopes)):
                for right in range(len(scopes)):
                    if left != right:
                        want = pairwise_overlap(scopes[left], scopes[right]) and (
                            groups is None or groups[left] == groups[right])
                        seen[want] += 1
                        self.assertEqual(overlaps(left, right), want, (scopes[left], scopes[right], groups))
        self.assertGreater(min(seen.values()), 3000)
        with self.assertRaises(ValueError):
            contract.Overlaps([["a"]], ["r", "s"])

    def test_the_scheduler_uses_the_same_sweep(self):
        from engineering_os.fiqr import schedule
        jobs = [schedule.Job("a", 1, (("e", 1),), paths=("docs",)), schedule.Job("b", 1, (("e", 1),), paths=("docs.md",)),
                schedule.Job("c", 1, (("e", 1),), paths=("DOCS/x",)), schedule.Job("d", 1, (("e", 1),), paths=("src",))]
        problem = schedule.ScheduleProblem(jobs, {"e": 2})
        self.assertEqual(problem.conflicts, {"a": {"c"}, "b": set(), "c": {"a"}, "d": set()})


class FinalReviewTests(unittest.TestCase):
    """Final review of a50df05: inputs the earlier tests never tried."""

    def test_a_nested_path_conflicts_whichever_task_holds_it(self):
        """TS-01: in every earlier case the parent path belonged to the task whose id sorts first."""
        from engineering_os.fiqr import bench, schedule
        for child, parent in (("a", "b"), ("b", "a")):
            records = [own(child, allowedPaths=["docs/fiqr/README.md"]), own(parent, allowedPaths=["docs"])]
            with self.subTest(child=child):
                self.assertEqual(contract.validate_graph(records)["conflicts"], [["a", "b"]])
                problem = schedule.from_tasks(records, {"claude-code": 2})
                for name, (function, kwargs) in sorted(bench.SCHEDULE_CONFIGURATIONS.items()):
                    result = function(problem, seed=1, **kwargs)
                    if result["plan"] is None:
                        self.assertEqual(result["status"], "unavailable", name)
                        continue
                    starts = sorted(result["plan"][job]["start"] for job in ("a", "b"))
                    self.assertGreaterEqual(starts[1], starts[0] + 10, name)

    def test_scope_sets_match_the_pairwise_rule(self):
        """Review of a50df05: scopes are folded once and compared as sets; the answer must not change."""
        rng = random.Random(87)
        parts = ["a", "A", "b", "docs", "Docs", "caf\u00e9", "cafe\u0301", "x.py"]

        def scope():
            return [("/".join(rng.choice(parts) for _ in range(rng.randint(1, 3)))) for _ in range(rng.randint(1, 4))]
        seen = {True: 0, False: 0}
        for _ in range(3000):
            left, right = scope(), scope()
            want = pairwise_overlap(left, right)
            seen[want] += 1
            self.assertEqual(contract.Overlaps([left, right])(0, 1), want, (left, right))
            self.assertEqual(contract.Overlaps([right, left])(0, 1), want, (right, left))
        self.assertGreater(min(seen.values()), 300)  # both answers are well exercised

    def test_a_plan_is_capped_and_each_scope_is_folded_once(self):
        """contract:F3: 256 tasks of 200 paths each took hours (every pair of paths folded both paths)."""
        records = [own(f"t{n:03d}", allowedPaths=[f"t{n:03d}/p{k:03d}" for k in range(200)]) for n in range(256)]
        started = time.perf_counter()
        self.assertEqual(contract.validate_graph(records)["conflicts"], [])
        self.assertLess(time.perf_counter() - started, 60)  # about one second here; hours before
        # Re-review of the fixes: the cap counts terminal tasks too, so it is four times the
        # scheduler's live limit; 256 live tasks and a completed one they depend on are a plan.
        done = own("c", state="completed", attempt=1, evidence=[{"kind": "tests", "sha256": "b" * 64}])
        live = [own(f"t{n:03d}", allowedPaths=[f"t{n:03d}"], dependencies=["c"]) for n in range(256)]
        from engineering_os.fiqr import schedule
        self.assertEqual(len(schedule.from_tasks([done] + live, {"claude-code": 2}).jobs), 256)
        tiny = [own(f"u{n:04d}", allowedPaths=[f"u{n:04d}"]) for n in range(contract.MAX_TASKS)]
        self.assertEqual(contract.MAX_TASKS, 1024)
        self.assertEqual(len(contract.validate_graph(tiny)["order"]), 1024)
        with self.assertRaisesRegex(ContractError, "1 to 1024 tasks"):
            contract.validate_graph(tiny + [own("t999")])
        small = records[:20]
        with mock.patch.object(contract, "_fold", wraps=contract._fold) as fold:
            contract.validate_graph(small)
        self.assertEqual(fold.call_count, 20 * 200 + 20)  # each path once, and each worktree once

    def test_a_claimed_or_retrying_record_carries_no_evidence(self):
        """TS-02: no test loaded a claimed record that already carried a receipt."""
        receipt = [{"kind": "tests", "sha256": DIGEST}]
        for state in ("claimed", "retry_wait"):
            lease = {"holder": "claude-1", "expiresAt": 1100} if state == "claimed" else KeyError
            record = task(state=state, fencingToken=1, lease=lease, evidence=receipt)
            with self.subTest(state=state), self.assertRaisesRegex(ContractError, "carries no evidence"):
                contract.validate_task(record)

    def test_a_worktree_with_a_double_slash_or_a_backslash_is_refused(self):
        """TS-03 and contract:F1: `//srv/work/a` escaped the shared-worktree check, and Git reads `\\`
        as a separator, so `.git\\hooks` and `..\\..\\etc` passed the .git and root checks."""
        for worktree in ("//srv/work/a", "/srv/repo/.git\\hooks", "/srv/work/..\\..\\etc", "/srv/work/a\\b"):
            with self.subTest(worktree=worktree), self.assertRaisesRegex(ContractError, "normalised absolute path"):
                contract.validate_task(task(worktree=worktree), allowed_roots=["/srv/work"])
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "t.json"
            path.write_text(json.dumps(task(worktree="/srv/work/..\\..\\etc")))
            done = subprocess.run([sys.executable, "-B", "-m", "engineering_os.fiqr", "validate-task", str(path),
                                   "--allowed-root", "/srv/work"], cwd=ROOT, capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 2, done.stdout)
            self.assertIn("backslashes", done.stderr)

    def test_a_repository_and_a_base_sha_must_match_whole(self):
        """TS-04 and TS-05: `match` for `fullmatch` survived every test."""
        for repository in ("example-org/example-repo/", "o/r/x", "example-org/example-repo extra", "o/r?x"):
            with self.subTest(repository=repository), self.assertRaisesRegex(ContractError, "owner/name"):
                contract.validate_graph([own("a", allowedPaths=["docs"]),
                                         own("b", repository=repository, allowedPaths=["docs"])])
        for base in ("a" * 40 + "-not-a-commit", "a" * 40 + "\n", "a" * 64 + "zzz"):
            with self.subTest(base=base), self.assertRaisesRegex(ContractError, "baseSha"):
                contract.validate_task(task(baseSha=base))
        self.assertEqual(contract.validate_task(task(baseSha="b" * 64))["baseSha"], "b" * 64)

    def test_every_code_point_hfs_ignores_is_dropped(self):
        """TS-06: the tests tried one or two code points of each range, so an off-by-one survived."""
        points = [*range(0x200C, 0x2010), *range(0x202A, 0x202F), *range(0x206A, 0x2070), 0xFEFF]
        self.assertEqual(contract.HFS_IGNORED, frozenset(map(chr, points)))
        for point in points:
            with self.subTest(point=hex(point)):
                with self.assertRaisesRegex(ContractError, "in any spelling"):
                    contract.validate_task(task(allowedPaths=[f".git{chr(point)}/hooks"]))
                with self.assertRaisesRegex(ContractError, "in any spelling"):
                    contract.validate_task(task(worktree=f"/srv/.g{chr(point)}it/w"))

    def test_a_runtime_is_rounded_up_to_whole_units(self):
        """TS-07: every test task ran 600 000 ms, a whole number of minutes."""
        from engineering_os.fiqr import schedule
        for runtime, units in ((90_000, 2), (30_000, 1), (60_000, 1), (60_001, 2), (600_000, 10)):
            with self.subTest(runtime=runtime):
                problem = schedule.from_tasks([task(maxRuntimeMs=runtime)], {"claude-code": 1})
                self.assertEqual(problem.jobs["fiqr-001"].duration, units)


if __name__ == "__main__":
    unittest.main()
