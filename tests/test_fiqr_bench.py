import json
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

from engineering_os.fiqr import bench, portfolio

ROOT = pathlib.Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs/evidence/fiqr-benchmarks.json"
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
            self.assertEqual(check["qiskit"], optional["qiskit"])
        cp_sat = [suite["solvers"]["cp-sat"]["status"] for suite in self.record["suites"] if suite["kind"] == "schedule"]
        self.assertEqual(set(cp_sat), {"unavailable"} if optional["ortools"] is None else {"measured"})

    def test_the_record_holds_no_private_path_or_identity(self):
        text = self.raw.decode("utf-8")
        for pattern in (r"/(?:home|root|tmp|Users)/", r"[\w.+-]+@[\w-]+\.[\w.]+", r"claude-(?:opus|sonnet|haiku|fable)"):
            self.assertIsNone(re.search(pattern, text), pattern)

    def test_selection_reads_the_record(self):
        digest = __import__("hashlib").sha256(self.raw).hexdigest()
        candidates = portfolio.candidates_from_evidence(self.record, digest, "schedule-30")
        self.assertEqual({c.name for c in candidates} & SCHEDULE_SOLVERS, SCHEDULE_SOLVERS)
        result = portfolio.select_solver(candidates, max_ms=60_000.0, min_feasibility=0.5, min_trials=5)
        self.assertEqual(result["policy"], portfolio.POLICY)
        with self.assertRaises(portfolio.PortfolioError):
            portfolio.candidates_from_evidence(self.record, digest, "no-such-suite")


class LabTests(unittest.TestCase):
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

    def test_the_command_line_selects_and_solves(self):
        done = subprocess.run([sys.executable, "-B", "-m", "engineering_os.fiqr", "select", "--evidence", str(EVIDENCE),
                               "--suite", "assignment-small", "--max-ms", "1000", "--min-trials", "5",
                               "--min-feasibility", "0.5"], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["policy"], portfolio.POLICY)
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "p.json"
            path.write_text(json.dumps({"items": ["a", "b"], "engines": ["x", "y"],
                                        "cost": [["a", "x", 1], ["a", "y", 2], ["b", "x", 1], ["b", "y", 1]],
                                        "separate": [["a", "b"]]}))
            solved = subprocess.run([sys.executable, "-B", "-m", "engineering_os.fiqr", "solve", str(path), "--solver",
                                     "exhaustive"], cwd=ROOT, capture_output=True, text=True, timeout=60)
            self.assertEqual(solved.returncode, 0, solved.stderr)
            self.assertEqual(json.loads(solved.stdout)["assignment"], {"a": "x", "b": "y"})


if __name__ == "__main__":
    unittest.main()
