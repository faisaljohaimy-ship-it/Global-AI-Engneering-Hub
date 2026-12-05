import importlib.util
import json
import math
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

from unittest import mock

from engineering_os.fiqr import bench, portfolio, schedule

ROOT = pathlib.Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs/evidence/fiqr-benchmarks.json"
README = ROOT / "docs/fiqr/README.md"
HAS_ORTOOLS = importlib.util.find_spec("ortools") is not None
TIMING = {"wallMs", "cpuMsMean", "peakKiBFirstInstance"}
ASSIGNMENT_SOLVERS = {"exhaustive", "greedy", "greedy+local-search", "simulated-annealing", "parallel-tempering",
                      "simulated-quantum-annealing"}
SCHEDULE_SOLVERS = {"critical-path-sgs", "sgs-annealing", "cp-sat"}


class RecordedEvidence(unittest.TestCase):
    def setUp(self):
        self.raw = EVIDENCE.read_bytes()
        self.record = json.loads(self.raw)

    def test_the_record_is_bound_to_the_current_sources(self):
        self.assertEqual(self.record["schema"], bench.SCHEMA)
        self.assertEqual(self.record["sources"], bench.source_digests(),
                         "re-record: python3 -m engineering_os.fiqr bench --out docs/evidence/fiqr-benchmarks.json")

    def test_the_claims_are_the_lab_rules(self):
        self.assertEqual(self.record["claims"], bench.CLAIMS)
        self.assertEqual(self.record["claims"]["quantumHardware"], "none used")
        self.assertIn("none claimed", self.record["claims"]["speedup"])

    def test_every_solver_is_reported_even_when_unavailable(self):
        suites = {suite["suite"]: suite for suite in self.record["suites"]}
        self.assertEqual(set(suites), {"assignment-small", "assignment-medium", "schedule-12", "schedule-30"})
        for name, suite in suites.items():
            expected = SCHEDULE_SOLVERS if suite["kind"] == "schedule" else ASSIGNMENT_SOLVERS
            self.assertLessEqual(expected, set(suite["solvers"]), name)
            for solver, stats in suite["solvers"].items():
                with self.subTest(suite=name, solver=solver):
                    self.assertIn(stats["status"], ("measured", "unavailable", "refused"))
                    self.assertLessEqual(stats["feasible"], stats["runs"])
                    self.assertLessEqual(stats["optimalHits"], stats["feasible"])
                    if stats["gap"]:
                        self.assertGreaterEqual(stats["gap"]["mean"], -1e-9, "a heuristic beat a proven optimum")
                        low, high = stats["gap"]["ci95"]
                        self.assertLessEqual(low, high)
                    if stats["status"] == "unavailable":
                        self.assertEqual(stats["runs"], 0)
                    self.assertEqual((stats["costUsd"], stats["costBasis"]), (bench.COST["costUsd"], bench.COST["costBasis"]))
                    self.assertIsInstance(stats["params"], dict)
                    if stats["family"] != "quantum-simulation":
                        self.assertNotIn("qubits", stats.get("means", {}), "a classical method uses no qubits")
        self.assertTrue(any(s.startswith("qaoa-simulated") for s in suites["assignment-small"]["solvers"]))
        self.assertEqual(suites["assignment-medium"]["solvers"]["qaoa-simulated-p1"]["status"], "refused")
        exhaustive = suites["assignment-small"]["solvers"]["exhaustive"]
        self.assertEqual(exhaustive["optimalHits"], exhaustive["feasible"])

    def test_the_cross_check_and_optional_versions_agree(self):
        check = self.record["crossCheck"]
        optional = self.record["optional"]
        if check is None:
            self.assertIsNone(optional["qiskit"])
        else:
            self.assertTrue(check["agrees"])
            self.assertLess(check["maxProbabilityDifference"], 1e-9)
            self.assertEqual(check["qiskit"], optional["qiskit"])
        cp_sat = [suite["solvers"]["cp-sat"]["status"] for suite in self.record["suites"] if suite["kind"] == "schedule"]
        self.assertEqual(set(cp_sat), {"unavailable"} if optional["ortools"] is None else {"measured"})

    def test_the_record_holds_no_private_path_or_identity(self):
        text = self.raw.decode("utf-8")
        for pattern in (r"/(?:home|root|tmp|Users)/", r"[\w.+-]+@[\w-]+\.[\w.]+", r"claude-(?:opus|sonnet|haiku|fable)"):
            self.assertIsNone(re.search(pattern, text), pattern)

    def test_a_rerun_reproduces_every_recorded_number_but_time(self):
        """Review of #87: the digest test bound the sources, but nothing tied the results to them."""
        recorded = {suite["suite"]: suite for suite in self.record["suites"]}["assignment-small"]
        again = bench._assignment_suite("assignment-small", recorded["size"], recorded["instanceSeeds"],
                                        bench.assignment_table("assignment-small"), self.record["seed"])
        self.assertEqual(again["size"], bench.ASSIGNMENT_SUITES["assignment-small"])
        self.assertEqual(set(again["solvers"]), set(recorded["solvers"]))
        for name, stats in again["solvers"].items():
            with self.subTest(solver=name):
                want = {key: value for key, value in recorded["solvers"][name].items() if key not in TIMING}
                got = json.loads(json.dumps({key: value for key, value in stats.items() if key not in TIMING}))
                # Review of #87: numbers within 1e-9 relative, so another interpreter's last bit is not a failure.
                self.assert_close(got, want, name)

    def assert_close(self, got, want, where):
        if isinstance(got, float) or isinstance(want, float):
            numbers = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (got, want))
            self.assertTrue(numbers and math.isclose(got, want, rel_tol=1e-9, abs_tol=1e-12), f"{where}: {got!r} != {want!r}")
        elif isinstance(want, dict) and isinstance(got, dict):
            self.assertEqual(set(got), set(want), where)
            for key in want:
                self.assert_close(got[key], want[key], f"{where}.{key}")
        elif isinstance(want, list) and isinstance(got, list):
            self.assertEqual(len(got), len(want), where)
            for index, (left, right) in enumerate(zip(got, want)):
                self.assert_close(left, right, f"{where}[{index}]")
        else:
            self.assertEqual(got, want, where)

    def test_the_readme_tables_are_generated_from_the_record(self):
        """Review of #87: a hand-copied figure drifted (0.469 for 0.468)."""
        text = README.read_text(encoding="utf-8")
        start, end = "<!-- fiqr-report:start -->\n", "<!-- fiqr-report:end -->"
        self.assertIn(start, text)
        block = text[text.index(start) + len(start):text.index(end)]
        self.assertEqual(block, bench.markdown(self.record))

    def test_the_record_supports_the_readme_conclusions(self):
        """Review of #87: after a re-record, a record in which every heuristic failed still passed every test,
        while the README kept its old conclusions. Each figure the conclusions state is checked here."""
        text = README.read_text(encoding="utf-8")
        said = text[text.index("**What the numbers support.**"):text.index("## Algorithms in the directive")]
        suites = {suite["suite"]: suite for suite in self.record["suites"]}
        small, medium = suites["assignment-small"]["solvers"], suites["assignment-medium"]["solvers"]
        s12, s30 = suites["schedule-12"]["solvers"], suites["schedule-30"]["solvers"]
        self.assertIsNotNone(self.record["optional"]["ortools"])
        self.assertTrue(self.record["crossCheck"]["agrees"])
        for name, suite in suites.items():
            with self.subTest(suite=name):
                self.assertEqual(suite["instances"], 10)
                exact = suite["solvers"]["cp-sat" if suite["kind"] == "schedule" else "exhaustive"]
                self.assertEqual((exact["status"], exact["optimalHits"]), ("measured", suite["optimumKnown"]))
        self.assertEqual((suites["schedule-30"]["optimumKnown"], s30["cp-sat"]["params"]["timeLimit"]), (9, 10.0))
        self.assertIn("hit its 10 s limit on one instance", said)
        missed = {name for name, stats in small.items() if stats["optimalHits"] < stats["runs"]}
        self.assertEqual((missed, small["simulated-quantum-annealing"]["optimalHits"]), ({"simulated-quantum-annealing"}, 9))
        self.assertIn("except simulated quantum annealing, which missed it once", said)
        probability = {name: small[name]["means"]["groundStateProbability"] for name in ("qaoa-simulated-p1", "qaoa-simulated-p2")}
        self.assertIn(f"{probability['qaoa-simulated-p1']:.3f} at p=1 and {probability['qaoa-simulated-p2']:.3f} at p=2", said)
        fastest_qaoa = min(stats["wallMs"]["p50"] for name, stats in small.items() if name.startswith("qaoa"))
        self.assertLess(small["exhaustive"]["wallMs"]["p95"], fastest_qaoa)
        counts = [medium[name]["feasible"] for name in ("simulated-annealing", "simulated-quantum-annealing", "parallel-tempering")]
        self.assertIn("Simulated annealing was feasible on {} of 10 instances, simulated quantum annealing on {} and "
                      "parallel tempering on {}".format(*counts), said)
        for name in ("simulated-annealing", "simulated-quantum-annealing", "parallel-tempering"):
            broke = medium[name]["failedRunsBreaking"]
            self.assertGreater(2 * broke.get("budget", 0), medium[name]["runs"] - medium[name]["feasible"], name)
        self.assertEqual(medium["greedy"]["failedRunsBreaking"], {"no assignment": 9})
        self.assertIn("Greedy found no assignment on 9 of 10", said)
        gaps = [stats["gap"]["mean"] for stats in (s12["sgs-annealing"], s12["critical-path-sgs"],
                                                  s30["sgs-annealing"], s30["critical-path-sgs"])]
        self.assertIn("mean gap {:.3f} against {:.3f} at 12 jobs, {:.3f} against {:.3f} at 30".format(*gaps), said)
        for stats in (s12, s30):
            self.assertGreater(stats["sgs-annealing"]["wallMs"]["p50"], 100 * stats["critical-path-sgs"]["wallMs"]["p50"])
            self.assertEqual([stats[n]["feasible"] for n in ("critical-path-sgs", "sgs-annealing")], [10, 10])
        self.assertIn("ran hundreds of times longer", said)

    def test_selection_reads_the_record(self):
        digest = __import__("hashlib").sha256(self.raw).hexdigest()
        candidates = portfolio.candidates_from_evidence(self.record, digest, "schedule-30")
        self.assertEqual({c.name for c in candidates} & SCHEDULE_SOLVERS, SCHEDULE_SOLVERS)
        result = portfolio.select_solver(candidates, max_ms=60_000.0, min_feasibility=0.5, min_trials=5)
        self.assertEqual(result["policy"], portfolio.POLICY)
        with self.assertRaises(portfolio.PortfolioError):
            portfolio.candidates_from_evidence(self.record, digest, "no-such-suite")
        broken = json.loads(self.raw)
        del broken["suites"][0]["solvers"]["greedy"]["costUsd"]
        with self.assertRaisesRegex(portfolio.PortfolioError, "malformed"):
            portfolio.candidates_from_evidence(broken, digest, broken["suites"][0]["suite"])


class LabTests(unittest.TestCase):
    def test_a_gap_below_a_proven_optimum_stops_the_run(self):
        self.assertAlmostEqual(bench.relative_gap(11.0, 10.0), 0.1, places=12)
        self.assertEqual(bench.relative_gap(-5.0, -5.0), 0.0)
        for objective, optimum in ((9.0, 10.0), (-6.0, -5.0)):
            with self.subTest(objective=objective), self.assertRaisesRegex(AssertionError, "beats the proven optimum"):
                bench.relative_gap(objective, optimum)

    def test_statistics_helpers(self):
        self.assertEqual(bench._percentile([3, 1, 2], 0.5), 2)
        self.assertAlmostEqual(bench._percentile([1, 2, 3, 4], 0.95), 3.85, places=12)
        self.assertIsNone(bench._percentile([], 0.5))
        self.assertEqual(bench._bootstrap([1.0, 2.0, 3.0], 5), bench._bootstrap([1.0, 2.0, 3.0], 5))
        self.assertIsNone(bench._bootstrap([], 1))

    def test_small_suites_run_and_judge_every_answer(self):
        from engineering_os.fiqr import solvers
        suite = bench._assignment_suite("t", {"items": 3, "engines": 2}, range(2),
                                        {"greedy": (solvers.solve_greedy, {}),
                                         "simulated-annealing": (solvers.solve_annealing, {"sweeps": 20, "restarts": 2})}, 1)
        self.assertEqual(suite["instances"], 2)
        self.assertEqual(suite["solvers"]["greedy"]["runs"], 2)
        plans = bench._schedule_suite("s", {"jobs": 5}, range(2), 1, 1.0)
        self.assertEqual(set(plans["solvers"]), SCHEDULE_SOLVERS)

    def test_write_returns_the_digest_of_the_bytes_written(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "r.json"
            digest = bench.write({"a": 1}, path)
            self.assertEqual(digest, __import__("hashlib").sha256(path.read_bytes()).hexdigest())
            with self.assertRaises(ValueError):
                bench.write({"a": float("nan")}, path)

    def fiqr(self, *args):
        return subprocess.run([sys.executable, "-B", "-m", "engineering_os.fiqr", *args], cwd=ROOT,
                              capture_output=True, text=True, timeout=120)

    def test_a_file_past_the_input_limit_is_refused_after_one_byte_more(self):
        """Re-review of 4b03bfb: no test wrote a file past 4 MiB, and a buffered read could fetch
        more than MAX_INPUT + 1 bytes. The descriptor is now read with os.read, exactly."""
        from engineering_os.fiqr import __main__ as cli
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "large.json"
            path.write_bytes(b"[" + b" " * (cli.MAX_INPUT - 2) + b"]")
            self.assertEqual(len(cli._load(path)[1]), cli.MAX_INPUT)
            # Well past the limit, so a read that is not bounded at MAX_INPUT + 1 is caught too.
            path.write_bytes(b"[" + b" " * (cli.MAX_INPUT + 4095) + b"]")
            real = os.read
            # os.read may return fewer bytes than asked; 1 MiB reads end exactly at the limit,
            # so a loop that stops there would accept a cut-off file.
            for most in (None, 1 << 20):
                with self.subTest(most=most):
                    sizes = []

                    def counting(descriptor, count):
                        data = real(descriptor, count if most is None else min(count, most))
                        sizes.append(len(data))
                        return data
                    with mock.patch("os.read", counting):
                        with self.assertRaisesRegex(ValueError, "larger than"):
                            cli._load(path)
                    self.assertEqual(sum(sizes), cli.MAX_INPUT + 1)
            done = self.fiqr("validate-task", str(path))
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertIn("larger than", done.stderr)

    def test_the_command_line_selects_and_solves(self):
        done = self.fiqr("select", "--evidence", str(EVIDENCE), "--suite", "assignment-small", "--max-ms", "1000",
                         "--min-trials", "5", "--min-feasibility", "0.5")
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual(result["policy"], portfolio.POLICY)
        digest = __import__("hashlib").sha256(EVIDENCE.read_bytes()).hexdigest()
        self.assertEqual(result["evidence"], {"sha256": digest, "suite": "assignment-small"})
        # Review of #87: at 10 trials the Wilson bound is at most 0.722, so the default 0.9 admits nothing.
        strict = self.fiqr("select", "--evidence", str(EVIDENCE), "--suite", "assignment-small", "--max-ms", "1000")
        self.assertEqual(strict.returncode, 1, strict.stderr)
        self.assertIsNone(json.loads(strict.stdout)["selected"])
        report = self.fiqr("report", "--evidence", str(EVIDENCE))
        self.assertEqual(report.returncode, 0, report.stderr)
        self.assertEqual(report.stdout, bench.markdown(json.loads(EVIDENCE.read_bytes())))
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "p.json"
            path.write_text(json.dumps({"items": ["a", "b"], "engines": ["x", "y"],
                                        "cost": [["a", "x", 1], ["a", "y", 2], ["b", "x", 1], ["b", "y", 1]],
                                        "separate": [["a", "b"]]}))
            solved = subprocess.run([sys.executable, "-B", "-m", "engineering_os.fiqr", "solve", str(path), "--solver",
                                     "exhaustive"], cwd=ROOT, capture_output=True, text=True, timeout=60)
            self.assertEqual(solved.returncode, 0, solved.stderr)
            self.assertEqual(json.loads(solved.stdout)["assignment"], {"a": "x", "b": "y"})

    def test_schedule_failures_are_labelled_by_status_and_a_refused_plan_stops_the_run(self):
        """Review of #87: every failed schedule run was labelled 'no plan', and the guard against a plan
        `check` refuses was unreachable because such a plan had already become None."""
        def no_plan(problem, seed=None, **_):
            return schedule._answer("critical-path-sgs", "classical-heuristic", problem, None, seed, {})

        def bad_plan(problem, seed=None, **_):
            plan = {job: {"engine": "nowhere", "start": 0} for job in problem.jobs}
            return schedule._answer("critical-path-sgs", "classical-heuristic", problem, plan, seed, {})

        with mock.patch.object(schedule, "solve_greedy", no_plan):
            suite = bench._schedule_suite("t", {"jobs": 4}, [1, 2], 0, 1.0)
        self.assertEqual(suite["solvers"]["critical-path-sgs"]["failedRunsBreaking"], {"no-plan": 2})
        with mock.patch.object(schedule, "solve_greedy", bad_plan), self.assertRaisesRegex(AssertionError, "refuses"):
            bench._schedule_suite("t", {"jobs": 4}, [1], 0, 1.0)

    def test_exit_codes_tell_refusal_from_no_answer(self):
        """Review of #87: a declined or unreadable input exited 1 ('no answer') or with a traceback."""
        with tempfile.TemporaryDirectory() as folder:
            big = pathlib.Path(folder) / "big.json"
            items = [f"i{k}" for k in range(9)]
            big.write_text(json.dumps({"items": items, "engines": ["x", "y", "z"],
                                       "cost": [[i, e, 1] for i in items for e in ("x", "y", "z")]}))
            self.assertEqual(self.fiqr("solve", str(big), "--solver", "qaoa-simulated").returncode, 2)
            deep = pathlib.Path(folder) / "deep.json"
            deep.write_text("[" * 100_000 + "]" * 100_000)
            done = self.fiqr("validate-task", str(deep))
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertNotIn("Traceback", done.stderr)
            done = self.fiqr("validate-task", "/dev/zero")
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertIn("not a regular file", done.stderr)
            # Re-review of #87: a folder opened, was refused by `open`, and leaked its descriptor.
            done = self.fiqr("validate-task", folder)
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertIn("not a regular file", done.stderr)
            if os.path.isdir("/proc/self/fd"):
                from engineering_os.fiqr import __main__ as cli
                before = len(os.listdir("/proc/self/fd"))
                for _ in range(5):
                    with self.assertRaisesRegex(ValueError, "not a regular file"):
                        cli._load(folder)
                self.assertEqual(len(os.listdir("/proc/self/fd")), before)
            if hasattr(os, "mkfifo"):
                # Review of #87: opening a named pipe with no writer blocked the command forever.
                pipe = pathlib.Path(folder) / "pipe.json"
                os.mkfifo(pipe)
                done = subprocess.run([sys.executable, "-B", "-m", "engineering_os.fiqr", "validate-task", str(pipe)],
                                      cwd=ROOT, capture_output=True, text=True, timeout=30)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn("not a regular file", done.stderr)
            tasks = pathlib.Path(folder) / "tasks.json"
            sys.path.insert(0, str(ROOT / "tests"))
            from test_fiqr_contract import task
            tasks.write_text(json.dumps([task()]))
            self.assertEqual(self.fiqr("plan", str(tasks), "--capacity", "claude-code=99999999").returncode, 2)
            planned = self.fiqr("plan", str(tasks), "--capacity", "claude-code=1", "--solver", "cp-sat")
            self.assertEqual(planned.returncode, 0 if HAS_ORTOOLS else 3, planned.stderr)


if __name__ == "__main__":
    unittest.main()
