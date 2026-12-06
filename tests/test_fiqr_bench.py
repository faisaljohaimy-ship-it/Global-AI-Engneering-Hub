import ast
import importlib.util
import json
import math
import os
import pathlib
import re
import statistics
import subprocess
import sys
import tempfile
import time
import unittest

from unittest import mock

from engineering_os.fiqr import bench, portfolio, qaoa, schedule

ROOT = pathlib.Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs/evidence/fiqr-benchmarks.json"
README = ROOT / "docs/fiqr/README.md"
SKIPPING = frozenset({"skip", "skipIf", "skipUnless", "skipTest", "SkipTest", "expectedFailure"})
# The prefix of the attributes unittest sets on a skipped or expected-to-fail test or class, written in two
# parts so that this file does not hold it.
UNITTEST_MARK = "__" + "unittest_"


def skip_uses(tree):
    """Each use of a unittest skip in `tree`, in the order ast.walk meets it.

    Verification of ed80f0c (TS12-06): a test skipped with skipIf or skipTest was not counted. Verification
    of d1cad33 (TS14-05): a skip imported under another name, a class's skip attribute and expectedFailure
    still went through. A name in SKIPPING is a use wherever it is read or imported, aliased or not, and so
    is any name, attribute or string holding unittest's own mark. A skip built from a computed name, as
    with getattr, is not found.
    """
    uses = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in SKIPPING:
            uses.append(node.attr)
        elif isinstance(node, ast.Name) and node.id in SKIPPING:
            uses.append(node.id)
        elif isinstance(node, ast.alias) and node.name in SKIPPING:
            uses.append(node.name)
        for text in (getattr(node, "attr", None), getattr(node, "id", None), getattr(node, "name", None),
                     getattr(node, "asname", None), getattr(node, "value", None)):
            if isinstance(text, str) and UNITTEST_MARK in text:
                uses.append(UNITTEST_MARK)
                break
    return uses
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
        self.assertIn("hit its 10 s limit on one instance without a proof", said)
        # Verification of 8daa53f: "that instance sets its p95 time" overstated it; with ten runs the
        # p95 is interpolated between the two slowest, and the sentence now says so.
        self.assertEqual((s30["cp-sat"]["runs"], s30["cp-sat"]["optimalHits"]), (10, 9))
        self.assertGreater(s30["cp-sat"]["wallMs"]["p95"], 200 * s30["cp-sat"]["wallMs"]["p50"])
        # Verification of 4b29f85: "that one run lifts p95" misattributed it; the second slowest, a proven
        # optimum, took about 4.4 s in a re-run and carries 45% of the interpolation's weight.
        self.assertIn("interpolated between the two slowest runs, so it reflects that run and the slowest proven one, "
                      "not a typical run: it is more than two hundred times the median", said)
        for overstated in ("sets its p95", "that one run lifts"):
            self.assertNotIn(overstated, said)
        missed = {name for name, stats in small.items() if stats["optimalHits"] < stats["runs"]}
        self.assertEqual((missed, small["simulated-quantum-annealing"]["optimalHits"]), ({"simulated-quantum-annealing"}, 9))
        self.assertIn("except simulated quantum annealing, which missed it once", said)
        probability = {name: small[name]["means"]["groundStateProbability"] for name in ("qaoa-simulated-p1", "qaoa-simulated-p2")}
        self.assertIn(f"ground-state probability of {probability['qaoa-simulated-p1']:.3f} and "
                      f"{probability['qaoa-simulated-p2']:.3f}", said)
        # Review of a50df05 (EV-4): the shots, the qubit range and the coverage were stated but neither
        # recorded nor checked; a README claiming 4096 shots over 11 or 12 qubits still passed.
        for name in ("qaoa-simulated-p1", "qaoa-simulated-p2"):
            self.assertEqual((small[name]["params"]["shots"], small[name]["ranges"]["qubits"]), (1024, [5, 6]), name)
        self.assertIn("its 1024 shots, over 32 or 64 bit strings (5 or 6 qubits), drew", said)
        spans = []
        for name in ("qaoa-simulated-p1", "qaoa-simulated-p2"):
            (low, high), (share_low, share_high) = (small[name]["ranges"][key] for key in ("distinctBitstrings", "bitstringCoverage"))
            spans += [low, high, f"{share_low:.0%}", f"{share_high:.0%}"]
        # Verification of 5ab95bb: "at p=1" also fitted qaoa-simulated-p1-cvar, whose figures differ;
        # each figure now names its configuration.
        self.assertIn("{} to {} distinct strings per instance with `qaoa-simulated-p1` ({} to {} of all) and {} to {} "
                      "with `qaoa-simulated-p2` ({} to {})".format(*spans), said)
        # Review of the fixes: "sampled most of them" was false at p=2 (44%), and a check of
        # coverage above 0.4 let it pass; the sentence now states only figures checked here.
        expected = [round(1024 * probability[name]) for name in ("qaoa-simulated-p1", "qaoa-simulated-p2")]
        self.assertIn("{:.3f} and {:.3f}, an expected {} and {} shots landed on the ground state".format(
            probability["qaoa-simulated-p1"], probability["qaoa-simulated-p2"], *expected), said)
        self.assertNotIn("at p=1", said)
        self.assertNotIn("most of them", said)
        fastest_qaoa = min(stats["wallMs"]["p50"] for name, stats in small.items() if name.startswith("qaoa"))
        self.assertLess(small["exhaustive"]["wallMs"]["p95"], fastest_qaoa)
        # Verification of 8daa53f: "faster than any QAOA run" claimed more than this comparison of a p95 and medians.
        self.assertIn("Exhaustive search, on the same instances, had a p95 time below the median time of every QAOA "
                      "configuration", said)
        # Verification of 4b29f85: exhaustive search enumerates 4 or 8 assignments; QAOA samples 32 or 64
        # bit strings, slack bits included, so "over the same space" was inexact.
        for overstated in ("faster than any QAOA run", "over the same space"):
            self.assertNotIn(overstated, said)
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
        # Verification of 5e86870 (EV10-02): "hundreds of times" was over a thousand at 12 jobs; the
        # sentence now states the bound the test checks.
        self.assertIn("ran more than a hundred times longer", said)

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


    def test_the_readme_keeps_its_corrected_limits_refusals_and_test_count(self):
        """Test-strength lens of the verification of 5e86870 (TS-01): reverting the README's corrected
        sentences (the deep-path figures that hold for ASCII paths, the list of what exit code 2 refuses)
        or its count of FIQR tests failed no test, though each correction was claimed to have one."""
        text = " ".join(README.read_text(encoding="utf-8").split())
        for sentence in (
                "Here, 1024 tasks of 200 paths of 255 ASCII characters took 13 to 17 s",
                "Paths under a folder such as `.github`, whose folded form holds `.git`, took 22 to 25 s",
                "together with one outside the BMP took 600 to 650 MB beyond the records",
                "it refuses a missing field that `report` or `select` needs (they read these only when present: the "
                "source digests, a solver's parameters and memory, the means and ranges of a solver's per-instance "
                "figures except QAOA's, which `report` prints, and the Qiskit cross-check; and a solver's gap and "
                "times only when they are not null)",
                "suites that are not a non-empty list of objects, whose names are not short lowercase identifiers "
                "(1 to 64 characters of a-z, 0-9, `+`, `.`, `_` and `-`, the first a letter or digit, as a solver's "
                "name is) or that share a name",
                "a string that is not text (a lone surrogate) or that holds a control or Unicode format character "
                "or a line or paragraph separator",
                "and the means and ranges of its per-instance figures (QAOA's shares, gate counts and depth, the "
                "QUBO size, CP-SAT's ratio to its lower bound)",
                "counts, and the ranges of per-instance counts, are integers from 0 to `10**12`",
                "the gap's count from the optimal runs (and at least 1) to the feasible runs",
                "times, memory, costs and per-instance figures at least 0, shares from 0 to 1, means and ranges of "
                "the same figures, each range from low to high with its mean within it, QAOA's figures all present "
                "or all absent, and present exactly for a measured quantum-simulation (QAOA) solver, a p50 time at "
                "most the p95, "
                "the mean gap and the gap interval from 0 to the largest gap, the interval from low to high",
                "and, against the suite, a solver's runs, proven-infeasible runs and refusals at most its instances, "
                "proven-infeasible runs at most its infeasible instances and a gap count at most its proven optima; "
                "a measured solver has a run or a proven-infeasible run, a refused solver was refused on every "
                "instance and an unavailable one "
                "was not, each count of failed runs breaking a rule is at least 1 and together they reach the failed "
                "runs, and a solver that was refused or unavailable has no runs, proven-infeasible runs, times or gap",
                "It also refuses an optional package's version that is not a non-empty string or null, and a Qiskit "
                "cross-check that is not null or an object holding Qiskit's version as a non-empty string, its qubits "
                "and depth as integers from 1 to `10**12`, a largest probability difference of at least 0, and an "
                "agreement that is true exactly when that difference is below 1e-9.",
                # Verification of d1cad33 (EV14-06): bare powers such as 2**63 rendered as bold text.
                "`bench` takes a seed from `-2**63` to `2**63 - 1`, a signed 64-bit integer. The bound is a choice: "
                "this check refuses a record's seed only past the float range, about `2**1024`, and the instance "
                "seeds, which count up from the seed, can pass `2**63 - 1`.",
                "It reads each suite once, so its time grows linearly with the record.",
                # Codex review of 09c9e17: the three rules it found unenforced are stated.
                "With a budget, every eligible pair needs its spend, and an explicit 0 is one: a pair left out is "
                "refused, not read as free.",
                "A renewal never shortens a lease. Attempts count from 0, so a record whose attempt has reached "
                "`maxAttempts` is refused.",
                "`report` escapes each ASCII punctuation character but `-` of a string it prints with a backslash "
                "(a `-` starts markup only at the start of a line, where `report` prints no string), so in "
                "CommonMark, and in pandoc's reading of GitHub Markdown, no string adds a table cell or row, raw "
                "HTML, an entity, a link, emphasis or a code span. A site that links names or numbers in rendered text, as GitHub links an "
                "@mention, an issue number or an emoji code, can still do so. The command is printed as a code span "
                "whose fence is longer than any run of backticks in it, with a space at each end where CommonMark "
                "would otherwise change its text. Names are ASCII identifiers, but other strings, such as a rule "
                "kind or a parameter, may hold any printable character, so two of them can look alike: a Cyrillic "
                "letter for a Latin one, or a blank such as U+3164, which is a letter and not a format character. "
                "Only control and format characters and separators are refused.",
                "not a typical run: it is more than two hundred times the median.",
                "and ran more than a hundred times longer. Neither matched CP-SAT."):
            with self.subTest(sentence=sentence[:60]):
                self.assertIn(sentence, text)
        # The two ratios the prose states hold in the committed record ("hundreds of times the median"
        # did not: CP-SAT's p95 on the 30-job suite is a few hundred times its median).
        suites = {suite["suite"]: suite["solvers"] for suite in json.loads(EVIDENCE.read_text(encoding="utf-8"))["suites"]}
        wall = suites["schedule-30"]["cp-sat"]["wallMs"]
        self.assertGreater(wall["p95"], 200 * wall["p50"])
        for name in ("schedule-12", "schedule-30"):
            with self.subTest(suite=name):
                self.assertGreater(suites[name]["sgs-annealing"]["wallMs"]["p50"],
                                   100 * suites[name]["critical-path-sgs"]["wallMs"]["p50"])
        # Counted from the sources, so the count is the same however the tests are discovered. Verification of
        # 79a47a0 (TS11-03): a second method of one name in a class was counted twice though unittest runs it
        # once, and the README's skip counts were not pinned; they are counted from the skip decorators.
        count, skips = 0, {"ortools": 0, "qiskit": 0}
        for name in ("test_fiqr_contract.py", "test_fiqr_solvers.py", "test_fiqr_bench.py"):
            tree = ast.parse((ROOT / "tests" / name).read_text(encoding="utf-8"))
            # Verification of ed80f0c (TS12-06): a test skipped any other way, with skipIf or skipTest, was not
            # counted, so the README's skip counts could go stale with this test passing. Only a skipUnless
            # decorator of a test method skips here; any other use of a skip is refused (see `skip_uses`).
            uses = skip_uses(tree)
            decorated = 0
            for node in tree.body:
                if isinstance(node, ast.ClassDef) and any(ast.unparse(base) == "unittest.TestCase" for base in node.bases):
                    tests = [item for item in node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                             and item.name.startswith("test")]
                    names = [item.name for item in tests]
                    self.assertEqual(len(names), len(set(names)), f"{name}: {node.name} defines a test name twice")
                    count += len(names)
                    for item in tests:
                        for decorator in item.decorator_list:
                            if isinstance(decorator, ast.Call) and ast.unparse(decorator.func) == "unittest.skipUnless":
                                condition = ast.unparse(decorator.args[0]).lower()
                                kinds = [kind for kind in skips if kind in condition]
                                self.assertEqual(len(kinds), 1, condition)
                                skips[kinds[0]] += 1
                                decorated += 1
            self.assertEqual(uses, ["skipUnless"] * decorated, f"{name}: a test is skipped other than by skipUnless")
        stated = re.findall(r"where all (\d+) FIQR tests passed", text)
        self.assertEqual(stated, [str(count)])
        words = dict(zip(("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"), range(1, 11)))
        stated = re.findall(r"\((\w+) are skipped without them: (\w+) need OR-Tools, .*?, and (\w+) needs? Qiskit\)", text)
        self.assertEqual([tuple(words[word] for word in found) for found in stated],
                         [(skips["ortools"] + skips["qiskit"], skips["ortools"], skips["qiskit"])])


    def test_the_skip_guard_finds_every_form_of_skip(self):
        """Verification of d1cad33 (TS14-05): `from unittest import skipIf as maybe`, a class's skip
        attribute and, once dropped from the guard's names, expectedFailure each skipped a test with the
        README's skip count unchanged. The guard is run here on each form."""
        mark = UNITTEST_MARK + "skip__"
        cases = {
            "@unittest.skipUnless(HAVE, 'x')\ndef test_a(self): pass": ["skipUnless"],
            "@unittest.skipIf(True, 'x')\ndef test_a(self): pass": ["skipIf"],
            "@unittest.skip('x')\ndef test_a(self): pass": ["skip"],
            "@unittest.expectedFailure\ndef test_a(self): pass": ["expectedFailure"],
            "@expectedFailure\ndef test_a(self): pass": ["expectedFailure"],
            "def test_a(self):\n    self.skipTest('x')": ["skipTest"],
            "def test_a(self):\n    raise unittest.SkipTest('x')": ["SkipTest"],
            "from unittest import skipIf as maybe\n@maybe(True, 'x')\ndef test_a(self): pass": ["skipIf"],
            "from unittest import expectedFailure as known": ["expectedFailure"],
            f"class T(unittest.TestCase):\n    {mark} = True": [UNITTEST_MARK],
            f"setattr(T, '{mark}', True)": [UNITTEST_MARK],
            f"T.{mark} = True": [UNITTEST_MARK],
            "from unittest import mock\nx = skipper = 1": [],
        }
        for source, uses in cases.items():
            with self.subTest(source=source):
                self.assertEqual(skip_uses(ast.parse(source)), uses)
        self.assertEqual(SKIPPING, {"skip", "skipIf", "skipUnless", "skipTest", "SkipTest", "expectedFailure"})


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

        # The bench runs the named configurations, so the table entry is what is replaced.
        with mock.patch.dict(bench.SCHEDULE_CONFIGURATIONS, {"critical-path-sgs": (no_plan, {})}):
            suite = bench._schedule_suite("t", {"jobs": 4}, [1, 2], 0, 1.0)
        self.assertEqual(suite["solvers"]["critical-path-sgs"]["failedRunsBreaking"], {"no-plan": 2})
        with mock.patch.dict(bench.SCHEDULE_CONFIGURATIONS, {"critical-path-sgs": (bad_plan, {})}), \
                self.assertRaisesRegex(AssertionError, "refuses"):
            bench._schedule_suite("t", {"jobs": 4}, [1], 0, 1.0)

    def test_exit_codes_tell_refusal_from_no_answer(self):
        """Review of #87: a declined or unreadable input exited 1 ('no answer') or with a traceback."""
        with tempfile.TemporaryDirectory() as folder:
            big = pathlib.Path(folder) / "big.json"
            items = [f"i{k}" for k in range(9)]
            big.write_text(json.dumps({"items": items, "engines": ["x", "y", "z"],
                                       "cost": [[i, e, 1] for i in items for e in ("x", "y", "z")]}))
            self.assertEqual(self.fiqr("solve", str(big), "--solver", "qaoa-simulated-p1").returncode, 2)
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



def row(status, wall, **changes):
    values = {"status": status, "family": "quantum-simulation", "feasible": status == "feasible", "gap": None,
              "wallMs": wall, "cpuMs": wall / 10, "extra": {}, "params": {"shots": 1024}, "rejected": None,
              "provenInfeasible": False, "peakKiB": None}
    values.update(changes)
    return values


class FinalReviewBenchTests(unittest.TestCase):
    """Final review of a50df05."""

    def fiqr(self, *args):
        return subprocess.run([sys.executable, "-B", "-m", "engineering_os.fiqr", *args], cwd=ROOT,
                              capture_output=True, text=True, timeout=120)

    def test_refused_runs_are_counted_and_kept_out_of_trials_and_times(self):
        """EV-1: a solver refused on 7 of 10 instances showed as 3/3 feasible, timed over its refusals."""
        rows = [row("feasible", 10.0, extra={"qubits": 5}), row("feasible", 20.0, extra={"qubits": 4}),
                *[row("refused", 0.01, extra={"quboVariables": 6}) for _ in range(3)]]
        summary = bench._summary(rows, 1)
        self.assertEqual((summary["status"], summary["runs"], summary["feasible"], summary["refusedRuns"]),
                         ("measured", 2, 2, 3))
        self.assertEqual((summary["wallMs"]["p50"], summary["cpuMsMean"]), (15.0, 1.5))
        self.assertEqual((summary["means"], summary["ranges"]), ({"qubits": 4.5}, {"qubits": [4, 5]}))
        self.assertEqual(bench._feasible(summary), "2/2 (3 refused)")
        everything = bench._summary([row("refused", 0.01) for _ in range(2)], 1)
        self.assertEqual((everything["status"], everything["runs"], everything["refusedRuns"], everything["wallMs"]),
                         ("refused", 0, 2, None))
        suite = bench._assignment_suite("assignment-small", bench.ASSIGNMENT_SUITES["assignment-small"],
                                        range(20261205, 20261215),
                                        {"qaoa-small": (qaoa.solve_qaoa, {"depth": 1, "shots": 256, "restarts": 1,
                                                                          "max_evals": 30, "max_qubits": 5})}, 20261205)
        stats = suite["solvers"]["qaoa-small"]
        self.assertEqual(stats["runs"] + stats["refusedRuns"], 10)
        self.assertTrue(stats["runs"] and stats["refusedRuns"], stats)
        self.assertLessEqual(stats["ranges"]["qubits"][1], 5)
        candidate = portfolio.SolverCandidate(name="qaoa-simulated-p1", family="quantum-simulation", available=True,
                                              trials=stats["runs"], feasible=stats["feasible"], mean_gap=0.0,
                                              p95_ms=1.0, cost_usd=0.0, evidence="c" * 64, refused=stats["refusedRuns"])
        chosen = portfolio.select_solver([candidate], max_ms=1e3, min_trials=1, min_feasibility=0.0)
        self.assertEqual(chosen["rejected"], {"qaoa-simulated-p1": f"refused {stats['refusedRuns']} instances of the suite"})
        with self.assertRaises(portfolio.PortfolioError):
            portfolio.SolverCandidate(**{**candidate.__dict__, "refused": -1})

    def test_selection_takes_any_iterable_and_refuses_anything_else(self):
        """EV-2: an iterator was used up by the name check, so every candidate vanished."""
        record = json.loads(EVIDENCE.read_bytes())
        candidates = portfolio.candidates_from_evidence(record, "c" * 64, "schedule-30")
        expected = portfolio.select_solver(candidates, max_ms=1e4, min_feasibility=0.5)
        self.assertIsNotNone(expected["selected"])
        for label, given in (("iterator", iter(candidates)), ("generator", (c for c in candidates)),
                             ("tuple", tuple(candidates))):
            with self.subTest(label):
                self.assertEqual(portfolio.select_solver(given, max_ms=1e4, min_feasibility=0.5), expected)
        for wrong in ([{"name": "x"}], [object()], [*candidates, "cp-sat"]):
            with self.subTest(wrong=type(wrong[-1]).__name__), self.assertRaisesRegex(portfolio.PortfolioError, "SolverCandidate"):
                portfolio.select_solver(wrong, max_ms=1.0)

    def test_every_recorded_name_runs_as_it_was_measured(self):
        """EV-3: `select` ranked configurations that `solve` and `plan` did not run under the same names."""
        from engineering_os.fiqr import problem
        record = json.loads(EVIDENCE.read_bytes())
        tables = {"assignment": bench.ASSIGNMENT_CONFIGURATIONS, "schedule": bench.SCHEDULE_CONFIGURATIONS}
        for suite in record["suites"]:
            for name, stats in suite["solvers"].items():
                with self.subTest(suite=suite["suite"], solver=name):
                    function, kwargs = tables[suite["kind"]][name]
                    instance = problem.random_problem(1, items=3, engines=2) if suite["kind"] == "assignment" \
                        else schedule.random_schedule(1, jobs=4)
                    params = function(instance, seed=1, **kwargs)["params"]
                    self.assertEqual({key: params.get(key) for key in stats["params"]}, stats["params"])
                    self.assertEqual(portfolio.runs_here(name), name != "cp-sat" or HAS_ORTOOLS)
        self.assertFalse(portfolio.runs_here("no-such-solver"))
        chosen = self.fiqr("select", "--evidence", str(EVIDENCE), "--suite", "assignment-small", "--max-ms", "1000",
                           "--min-trials", "5", "--min-feasibility", "0.5")
        self.assertEqual(chosen.returncode, 0, chosen.stderr)
        result = json.loads(chosen.stdout)
        small = next(row for row in record["suites"] if row["suite"] == "assignment-small")["solvers"]
        self.assertEqual(result["configurations"], {row["name"]: small[row["name"]]["params"] for row in result["ranking"]})
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "p.json"
            path.write_text(json.dumps(problem.random_problem(3, items=3, engines=2).to_json()))
            for name in ("simulated-annealing", "qaoa-simulated-p1-cvar"):
                solved = self.fiqr("solve", str(path), "--solver", name)
                self.assertIn(solved.returncode, (0, 1), solved.stderr)
                output = json.loads(solved.stdout)
                self.assertEqual(output["configuration"], name)
                self.assertEqual({key: output["params"].get(key) for key in small[name]["params"]}, small[name]["params"])

    def test_no_answer_exits_1(self):
        """TS-09: no test expected exit 1 from `solve` or `plan`."""
        sys.path.insert(0, str(ROOT / "tests"))
        from test_fiqr_contract import task
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "p.json"
            path.write_text(json.dumps({"items": ["a", "b"], "engines": ["x"], "cost": [["a", "x", 1], ["b", "x", 1]],
                                        "capacity": {"x": 1}}))
            for name in ("exhaustive", "greedy", "greedy+local-search"):
                with self.subTest(solver=name):
                    done = self.fiqr("solve", str(path), "--solver", name)
                    self.assertEqual(done.returncode, 1, done.stderr)
                    self.assertIsNone(json.loads(done.stdout)["assignment"])
            tasks = pathlib.Path(folder) / "tasks.json"
            tasks.write_text(json.dumps([task(maxCostUsd=1)]))
            done = self.fiqr("plan", str(tasks), "--capacity", "claude-code=1", "--budget", "0.5")
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertIsNone(json.loads(done.stdout)["plan"])

    def test_a_run_on_a_proven_infeasible_instance_is_not_a_trial(self):
        """TS-10: no suite had an infeasible instance, so dropping the exclusion survived."""
        from engineering_os.fiqr import solvers
        suite = bench._assignment_suite("t", {"items": 2, "engines": 1, "separations": 1}, range(1),
                                        {"greedy": (solvers.solve_greedy, {})}, 0)
        self.assertEqual(suite["infeasibleInstances"], 1)
        stats = suite["solvers"]["greedy"]
        self.assertEqual((stats["runs"], stats["feasible"], stats["provenInfeasibleRuns"], stats["failedRunsBreaking"]),
                         (0, 0, 1, {}))

    def test_malformed_input_exits_2_without_a_traceback(self):
        """contract:F2 and TS-13: TypeError and KeyError escaped `solve` and `report` with exit 1."""
        record = json.loads(EVIDENCE.read_bytes())
        broken = json.loads(EVIDENCE.read_bytes())
        del broken["suites"][0]["solvers"]["greedy"]["family"]
        partial = {"schema": bench.SCHEMA}
        problems = {
            "a list for a name": {"items": ["a"], "engines": ["e"], "cost": [[["a"], "e", 1]]},
            "a list in a pair": {"items": ["a", "b"], "engines": ["x"], "cost": [["a", "x", 1], ["b", "x", 1]],
                                 "separate": [[["a"], "b"]]},
            "a huge int": {"items": ["a"], "engines": ["x"], "cost": [["a", "x", 10 ** 400]]},
        }
        with tempfile.TemporaryDirectory() as folder:
            for name, value in problems.items():
                path = pathlib.Path(folder) / "p.json"
                path.write_text(json.dumps(value))
                with self.subTest(name):
                    done = self.fiqr("solve", str(path))
                    self.assertEqual(done.returncode, 2, done.stderr)
                    self.assertNotIn("Traceback", done.stderr)
            for name, value in (("schema only", partial), ("a solver without a family", broken)):
                path = pathlib.Path(folder) / "r.json"
                path.write_text(json.dumps(value))
                with self.subTest(name):
                    done = self.fiqr("report", "--evidence", str(path))
                    self.assertEqual(done.returncode, 2, done.stderr)
                    self.assertIn("malformed", done.stderr)
                    self.assertNotIn("Traceback", done.stderr)
        self.assertTrue(bench.markdown(record))

    @unittest.skipUnless(HAS_ORTOOLS, "without OR-Tools, CP-SAT stops before it reads the seed")
    def test_the_bench_takes_any_seed(self):
        """cpsat:F1: `bench --seed 2147483648` crashed in CP-SAT after the assignment suites had run."""
        suite = bench._schedule_suite("s", {"jobs": 4}, [1], 2 ** 31, 1.0)
        self.assertEqual(suite["solvers"]["cp-sat"]["status"], "measured")


    def test_the_bench_refuses_a_seed_past_a_signed_64_bit_integer(self):
        """Verification of 5e86870 (EV10-03): `bench --seed 10**309` ran and wrote a record whose seeds
        `report` and `select` refuse. The seed is now checked before any suite runs. Verification of
        79a47a0 (E-R11-03, TS11-07): the bound refused -2**63, which is a signed 64-bit integer."""
        says = f"the seed must be an integer from {-2 ** 63} to {2 ** 63 - 1}"
        ran = RuntimeError("the first suite ran")
        with mock.patch.object(bench, "_assignment_suite", side_effect=ran) as first:
            for seed in (10 ** 309, 2 ** 63, -(2 ** 63) - 1, 1.5, True, "7"):
                with self.subTest(seed=seed):
                    with self.assertRaisesRegex(ValueError, re.escape(says)):
                        bench.run(quick=True, seed=seed)
            first.assert_not_called()
            for seed in (2 ** 63 - 1, -(2 ** 63), 0):
                with self.subTest(seed=seed):
                    with self.assertRaises(RuntimeError) as caught:
                        bench.run(quick=True, seed=seed)
                    self.assertIs(caught.exception, ran)
        with tempfile.TemporaryDirectory() as folder:
            out = pathlib.Path(folder) / "record.json"
            done = subprocess.run([sys.executable, "-B", "-m", "engineering_os.fiqr", "bench", "--quick",
                                   "--seed", str(10 ** 309), "--out", str(out)],
                                  cwd=ROOT, capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertEqual(done.stderr, f"fiqr: {says}\n")
            self.assertFalse(out.exists())


class FixReviewBenchTests(unittest.TestCase):
    """Independent review of the fixes for a50df05."""

    def fiqr(self, *args):
        return subprocess.run([sys.executable, "-B", "-m", "engineering_os.fiqr", *args], cwd=ROOT,
                              capture_output=True, text=True, timeout=120)

    def test_a_library_refusal_names_the_suite_and_the_solver(self):
        """Test-strength lens of the verification of 5e86870 (TS-06): with the suite's name dropped in
        `candidates_from_suite`, a refusal read "suite None", and no test noticed. The candidate's own
        refusals (here a negative mean gap) named neither (EV10-05)."""
        for change, says in ((lambda stats: stats.pop("runs"), "malformed statistics"),
                             (lambda stats: stats["gap"].update(mean=-0.5), "mean_gap must be in [0.0, inf]")):
            with self.subTest(says=says):
                record = json.loads(EVIDENCE.read_bytes())
                entry = next(suite for suite in record["suites"] if suite["suite"] == "schedule-12")
                change(entry["solvers"]["critical-path-sgs"])
                with self.assertRaisesRegex(portfolio.PortfolioError,
                                            re.escape(f"suite 'schedule-12', solver 'critical-path-sgs': {says}")):
                    portfolio.candidates_from_evidence(record, "c" * 64, "schedule-12")

    def test_select_refuses_a_record_with_foreign_entries_as_report_does(self):
        """A non-object before the suite passed the candidate check, then crashed the new lookup.

        Verification of 8daa53f: `select` ranked from this record while `report` refused it, so
        both now refuse it (exit 2). The library reader still skips foreign entries.
        """
        record = json.loads(EVIDENCE.read_bytes())
        # Bound to this checkout here, so the test does not depend on the committed record's digests.
        record["sources"] = bench.source_digests()
        clean = portfolio.candidates_from_evidence(record, "c" * 64, "schedule-30")
        record["suites"].insert(0, 7)
        record["suites"].insert(1, None)
        self.assertEqual(portfolio.candidates_from_evidence(record, "c" * 64, "schedule-30"), clean)
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "r.json"
            path.write_text(json.dumps(record))
            for args in (("select", "--evidence", str(path), "--suite", "schedule-30", "--max-ms", "10000",
                          "--min-feasibility", "0.7"), ("report", "--evidence", str(path))):
                with self.subTest(command=args[0]):
                    done = self.fiqr(*args)
                    self.assertNotIn("Traceback", done.stderr)
                    self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
                    self.assertIn("malformed", done.stderr)

    def test_select_says_whether_the_record_matches_this_checkout(self):
        record = json.loads(EVIDENCE.read_bytes())
        # Digests computed here: whether the committed record matches is the binding test's question.
        record["sources"] = bench.source_digests()
        params, same = portfolio.recorded_configurations(record, "assignment-small", ["simulated-annealing"])
        self.assertTrue(same)
        self.assertEqual(params["simulated-annealing"], record["suites"][0]["solvers"]["simulated-annealing"]["params"])
        record["sources"]["engineering_os/fiqr/bench.py"] = "0" * 64
        self.assertFalse(portfolio.recorded_configurations(record, "assignment-small", [])[1])
        with self.assertRaises(portfolio.PortfolioError):
            portfolio.recorded_configurations(record, "assignment-small", ["no-such-solver"])

    def test_a_huge_integer_in_a_record_exits_2_without_a_traceback(self):
        """`report` and `select` converted a 401-digit JSON integer to a float and raised OverflowError."""
        for where in (("wallMs", "p95"), ("gap", "mean")):
            record = json.loads(EVIDENCE.read_bytes())
            record["suites"][3]["solvers"]["cp-sat"][where[0]][where[1]] = 10 ** 400
            with tempfile.TemporaryDirectory() as folder:
                path = pathlib.Path(folder) / "r.json"
                path.write_text(json.dumps(record))
                for args in (("report", "--evidence", str(path)),
                             ("select", "--evidence", str(path), "--suite", "schedule-30", "--max-ms", "1e4")):
                    with self.subTest(where=where, command=args[0]):
                        done = self.fiqr(*args)
                        self.assertEqual(done.returncode, 2, done.stderr)
                        self.assertNotIn("Traceback", done.stderr)
        with self.assertRaisesRegex(portfolio.PortfolioError, "finite"):
            portfolio._finite(10 ** 400, "p95_ms")
        self.assertEqual(portfolio._finite(10 ** 300, "p95_ms"), 1e300)

    def test_a_solver_refused_everywhere_keeps_the_sizes_it_was_refused_for(self):
        """The recorded QUBO size of the refused medium QAOA (28.2 on average) had dropped out."""
        summary = bench._summary([row("refused", 0.01, extra={"quboVariables": n}) for n in (25, 30)], 1)
        self.assertEqual((summary["status"], summary["means"], summary["ranges"]),
                         ("refused", {"quboVariables": 27.5}, {"quboVariables": [25, 30]}))
        record = json.loads(EVIDENCE.read_bytes())
        medium = next(s for s in record["suites"] if s["suite"] == "assignment-medium")["solvers"]["qaoa-simulated-p1"]
        self.assertEqual((medium["status"], medium["refusedRuns"]), ("refused", 10))
        self.assertGreater(medium["ranges"]["quboVariables"][0], 12)

    def test_refused_and_not_installed_is_recorded_as_unavailable(self):
        """CP-SAT checks its bound before importing OR-Tools, so one suite can hold both."""
        summary = bench._summary([row("refused", 0.01), row("unavailable", 0.01), row("unavailable", 0.01)], 1)
        self.assertEqual((summary["status"], summary["refusedRuns"], summary["runs"]), ("unavailable", 1, 0))
        self.assertEqual(bench._summary([row("unavailable", 0.01)], 1)["status"], "unavailable")

    def test_available_cannot_admit_a_name_this_checkout_does_not_configure(self):
        record = json.loads(EVIDENCE.read_bytes())
        suite = next(s for s in record["suites"] if s["suite"] == "schedule-30")
        suite["solvers"]["foreign-solver"] = dict(suite["solvers"]["critical-path-sgs"])
        candidates = portfolio.candidates_from_evidence(record, "c" * 64, "schedule-30",
                                                        available={"foreign-solver", "critical-path-sgs"})
        usable = {c.name for c in candidates if c.available}
        self.assertEqual(usable, {"critical-path-sgs"})
        self.assertFalse(portfolio.configured("foreign-solver"))


class VerifyFixesBenchTests(unittest.TestCase):
    """Independent verification of 5ab95bb."""

    def fiqr(self, *args):
        return subprocess.run([sys.executable, "-B", "-m", "engineering_os.fiqr", *args], cwd=ROOT,
                              capture_output=True, text=True, timeout=120)

    def write(self, folder, text):
        path = pathlib.Path(folder) / "r.json"
        path.write_text(text)
        return str(path)

    def test_a_huge_run_count_is_refused_not_a_traceback(self):
        """P2: a `runs` of 10**160 overflowed the Wilson bound's floats: a traceback and exit 1."""
        record = json.loads(EVIDENCE.read_bytes())
        record["suites"][0]["solvers"]["greedy"]["runs"] = 10 ** 160
        with tempfile.TemporaryDirectory() as folder:
            done = self.fiqr("select", "--evidence", self.write(folder, json.dumps(record)), "--suite",
                             "assignment-small", "--max-ms", "1000", "--min-feasibility", "0.5", "--min-trials", "5")
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(done.returncode, 2, done.stderr)
        for trials in (10 ** 160, portfolio.MAX_TRIALS + 1):
            with self.subTest(trials=trials):
                with self.assertRaises(portfolio.PortfolioError):
                    portfolio.wilson_lower(1, trials)
                with self.assertRaises(portfolio.PortfolioError):
                    portfolio.SolverCandidate(name="greedy", family="classical-heuristic", available=True,
                                              trials=trials, feasible=1, mean_gap=0.0, p95_ms=1.0, cost_usd=0.0,
                                              evidence="c" * 64)
        self.assertGreater(portfolio.wilson_lower(portfolio.MAX_TRIALS, portfolio.MAX_TRIALS), 0.99)
        with self.assertRaises(portfolio.PortfolioError):
            portfolio.wilson_lower(True, 2)

    def test_available_cannot_admit_a_solver_that_cannot_run_here(self):
        """`available` named cp-sat on a host without OR-Tools, and cp-sat was selected."""
        record = json.loads(EVIDENCE.read_bytes())
        with mock.patch.object(portfolio, "runs_here", lambda name: name != "cp-sat"):
            candidates = portfolio.candidates_from_evidence(record, "c" * 64, "schedule-30",
                                                            available={"cp-sat", "sgs-annealing"})
        self.assertEqual({c.name: c.available for c in candidates},
                         {"cp-sat": False, "critical-path-sgs": False, "sgs-annealing": True})

    def test_report_refuses_a_suite_list_of_the_wrong_shape_or_a_number_that_is_not_finite(self):
        """`suites` as an object or a string printed a header-only report; 1e400 printed "inf"."""
        record = json.loads(EVIDENCE.read_bytes())
        text = EVIDENCE.read_text()
        cases = {"object": json.dumps({**record, "suites": {}}), "string": json.dumps({**record, "suites": ""}),
                 "entry": json.dumps({**record, "suites": [*record["suites"], 7]})}
        first = json.dumps(record["suites"][0]["solvers"]["exhaustive"]["wallMs"]["p50"])
        self.assertEqual(text.count(f'"p50": {first}'), 1)
        cases["1e400"] = text.replace(f'"p50": {first}', '"p50": 1e400')
        cases["-1e400"] = text.replace(f'"p50": {first}', '"p50": -1e400')
        for name, body in cases.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as folder:
                done = self.fiqr("report", "--evidence", self.write(folder, body))
                self.assertNotIn("Traceback", done.stderr)
                self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
                self.assertIn("malformed", done.stderr)
                with self.assertRaises(ValueError):
                    bench.markdown(json.loads(body))


# A '|' that splits a Markdown table cell: one after an even run of backslashes, none included.
UNESCAPED_BAR = re.compile(r"(?<!\\)(?:\\\\)*\|")


class VerifyFixesAgainBenchTests(unittest.TestCase):
    """Independent verification of 8daa53f: `report` and `select` refuse the same records."""

    def fiqr(self, *args):
        return subprocess.run([sys.executable, "-B", "-m", "engineering_os.fiqr", *args], cwd=ROOT,
                              capture_output=True, text=True, timeout=120)

    def refused_by_both(self, record, text=None, says=()):
        """Both commands exit 2 without a traceback, and the message holds each of `says`."""
        body = json.dumps(record) if text is None else text
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "r.json"
            path.write_text(body)
            for args in (("report", "--evidence", str(path)),
                         ("select", "--evidence", str(path), "--suite", "assignment-small", "--max-ms", "1000",
                          "--min-feasibility", "0.5")):
                with self.subTest(command=args[0]):
                    done = self.fiqr(*args)
                    self.assertNotIn("Traceback", done.stderr)
                    self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
                    for phrase in ("malformed", *says):
                        self.assertIn(phrase, done.stderr)
        with self.assertRaises(ValueError) as refused:
            bench.check_record(json.loads(body))
        for phrase in says:
            self.assertIn(phrase, str(refused.exception))

    def refused_by_check(self, record, says=()):
        """`check_record`, which both commands apply, refuses `record` with each of `says` in its message."""
        with self.assertRaises(ValueError) as refused:
            bench.check_record(record)
        for phrase in ("malformed", *says):
            self.assertIn(phrase, str(refused.exception))

    def test_both_commands_accept_the_committed_record(self):
        record = json.loads(EVIDENCE.read_bytes())
        self.assertIs(bench.check_record(record), record)
        # Verification of 4b29f85: the tests used bench.MAX_RUNS + 1, so the documented 10**12 was not pinned.
        self.assertEqual((portfolio.MAX_TRIALS, bench.MAX_RUNS), (10 ** 12, 10 ** 12))

    def test_a_count_of_the_wrong_type_or_size_is_refused_by_both(self):
        """`report` printed runs of 10**12 + 1, true, -1, "ten" or null and exited 0."""
        for key in ("runs", "feasible", "refusedRuns", "optimalHits"):
            for value in (bench.MAX_RUNS + 1, True, -1, "ten", None, 1.0):
                with self.subTest(key=key, value=value):
                    record = json.loads(EVIDENCE.read_bytes())
                    record["suites"][0]["solvers"]["greedy"][key] = value
                    self.refused_by_both(record)
        record = json.loads(EVIDENCE.read_bytes())
        stats = record["suites"][0]["solvers"]["greedy"]
        stats["feasible"] = stats["runs"] + 1
        self.refused_by_both(record)

    def test_refused_runs_are_bounded_like_trials(self):
        """No test held `refusedRuns` to the trial bound."""
        with self.assertRaises(portfolio.PortfolioError):
            portfolio.SolverCandidate(name="greedy", family="classical-heuristic", available=True, trials=1,
                                      feasible=1, mean_gap=0.0, p95_ms=1.0, cost_usd=0.0, evidence="c" * 64,
                                      refused=portfolio.MAX_TRIALS + 1)
        portfolio.SolverCandidate(name="greedy", family="classical-heuristic", available=True, trials=1,
                                  feasible=1, mean_gap=0.0, p95_ms=1.0, cost_usd=0.0, evidence="c" * 64,
                                  refused=portfolio.MAX_TRIALS)

    def test_the_wilson_bound_checks_its_z(self):
        """The new check of `z` had no test; without it nan gave 0.0 and 10**400 an OverflowError."""
        for z in (math.nan, -1.0, 11.0, 10 ** 400, "1.96", True):
            with self.subTest(z=z), self.assertRaises(portfolio.PortfolioError):
                portfolio.wilson_lower(5, 10, z=z)
        self.assertGreater(portfolio.wilson_lower(5, 10, z=10.0), 0.0)
        self.assertEqual(portfolio.wilson_lower(5, 10, z=0.0), 0.5)

    def test_a_record_nested_past_the_limit_is_refused_by_both(self):
        """No test covered the nesting limit; without it a record nested 900 deep printed, exit 0."""
        def nested(levels):
            value = []
            for _ in range(levels - 1):
                value = [value]
            return value
        record = json.loads(EVIDENCE.read_bytes())
        record["deep"] = nested(64)
        self.assertIs(bench.check_record(record), record)
        for levels in (65, 900):
            with self.subTest(levels=levels):
                record["deep"] = nested(levels)
                with self.assertRaisesRegex(ValueError, "nested too deeply"):
                    bench.check_record(record)
                self.refused_by_both(record)

    def test_a_record_without_suites_or_with_malformed_statistics_is_refused_by_both(self):
        """An empty suite list printed a header-only report and exited 0."""
        cases = {"no suites": lambda r: r.update(suites=[]),
                 "status": lambda r: r["suites"][0]["solvers"]["greedy"].update(status="fine"),
                 "family": lambda r: r["suites"][0]["solvers"]["greedy"].update(family=None),
                 "wall": lambda r: r["suites"][0]["solvers"]["greedy"]["wallMs"].update(p95=-1.0),
                 "wall type": lambda r: r["suites"][0]["solvers"]["greedy"].update(wallMs=[1, 2]),
                 "measured without times": lambda r: r["suites"][0]["solvers"]["greedy"].update(wallMs=None),
                 "gap": lambda r: r["suites"][0]["solvers"]["greedy"]["gap"].update(mean="0"),
                 "interval": lambda r: r["suites"][0]["solvers"]["greedy"]["gap"].update(ci95=[0.0]),
                 "cost": lambda r: r["suites"][0]["solvers"]["greedy"].update(costUsd=-0.5),
                 "suite name": lambda r: r["suites"][0].update(suite=3),
                 "suite count": lambda r: r["suites"][0].update(instances=True),
                 "solvers": lambda r: r["suites"][0].update(solvers=[]),
                 "a solver": lambda r: r["suites"][0]["solvers"].update(greedy=7),
                 # Refused by the selector's own checks: a negative gap, a family or name it does not
                 # know, or two suites of one name.
                 "negative gap": lambda r: r["suites"][0]["solvers"]["greedy"]["gap"].update(mean=-0.5),
                 "unknown family": lambda r: r["suites"][0]["solvers"]["greedy"].update(family="oracle"),
                 "solver name": lambda r: r["suites"][1]["solvers"].update(Greedy=r["suites"][1]["solvers"]["greedy"]),
                 "two suites of one name": lambda r: r["suites"].append(r["suites"][0]),
                 # Refused by the report alone: a field only it prints.
                 "no environment": lambda r: r.pop("environment"),
                 "qaoa means": lambda r: r["suites"][0]["solvers"]["qaoa-simulated-p1"]["means"].pop("cx")}
        for name, change in cases.items():
            with self.subTest(case=name):
                record = json.loads(EVIDENCE.read_bytes())
                change(record)
                self.refused_by_both(record)

    def test_a_malformed_statistic_is_named_by_suite_solver_and_field(self):
        """Mutation check of 4b29f85: the cases above change only the measured `greedy` solver, and the
        selector or the report refuses most of them too, so removing a statistics rule failed no test.
        Here each rule is the only one that refuses its case, or the only one that names the field:
        `optimalHits` past `runs`, a negative p50 and a refused solver's malformed gap pass both readers,
        and the readers' own messages for a negative cost or a measured solver without times name no
        solver or field."""
        def runs_plus_one(key):
            return lambda s: s.update({key: s["runs"] + 1})
        cases = [
            ("assignment-small", "greedy", runs_plus_one("feasible"), "feasible exceeds runs"),
            ("assignment-small", "greedy", runs_plus_one("optimalHits"), "optimalHits exceeds runs"),
            ("assignment-small", "greedy", lambda s: s["wallMs"].update(p50=-1.0), "wallMs needs p50 and p95"),
            ("assignment-small", "greedy", lambda s: s["wallMs"].update(p95=-1.0), "wallMs needs p50 and p95"),
            ("assignment-small", "greedy", lambda s: s.update(costUsd=-0.5), "costUsd is negative"),
            ("assignment-small", "greedy", lambda s: s.update(wallMs=None), "a measured solver needs wallMs"),
            ("assignment-medium", "qaoa-simulated-p1", runs_plus_one("feasible"), "feasible exceeds runs"),
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s.update(costUsd=-1.0), "costUsd is negative"),
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s.update(gap="x"), "gap must be an object"),
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s.update(gap={"mean": "x", "ci95": [0.0, 0.0]}),
             "gap.mean: must be a number"),
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s.update(gap={"mean": 0.0, "ci95": [0.0]}),
             "gap.ci95 must be a pair"),
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s.update(gap={"mean": 0.0, "ci95": ["a", "b"]}),
             "gap.ci95: must be a number"),
            # Verification of 4b29f85 (EV-03): booleans, null and a boolean time.
            ("assignment-small", "greedy", lambda s: s["gap"].update(ci95=[True, False]), "gap.ci95: must be a number"),
            ("assignment-small", "greedy", lambda s: s["gap"].update(ci95=None), "gap.ci95 must be a pair"),
            ("assignment-small", "greedy", lambda s: s["wallMs"].update(p50=True), "wallMs.p50: must be a number"),
            # EV-05: a status that disagrees with the counts.
            ("assignment-small", "greedy", lambda s: s.update(status="refused"),
             "status 'refused', but a solver not measured has no runs"),
            ("assignment-small", "greedy", lambda s: s.update(status="unavailable"),
             "status 'unavailable', but a solver not measured has no runs"),
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s.update(refusedRuns=0), "a refused solver needs refusedRuns"),
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s.update(wallMs={"p50": 1.0, "p95": 1.0}),
             "status 'refused', but a solver not measured has no runs, proven-infeasible runs, wallMs, cpuMsMean or gap"),
            # F4: the counts of failed runs that broke each rule.
            ("assignment-medium", "greedy", lambda s: s.update(failedRunsBreaking={"no assignment": "ten"}),
             "failedRunsBreaking.no assignment: must be an integer"),
            ("assignment-medium", "greedy", lambda s: s.update(failedRunsBreaking={"budget": -1}),
             "failedRunsBreaking.budget: must be an integer"),
            ("assignment-medium", "greedy", lambda s: s.update(failedRunsBreaking={"budget": True}),
             "failedRunsBreaking.budget: must be an integer"),
            ("assignment-medium", "greedy", lambda s: s.update(failedRunsBreaking={"no assignment": 10}),
             "failedRunsBreaking.no assignment exceeds the failed runs"),
            ("assignment-medium", "greedy", lambda s: s.update(failedRunsBreaking=[1]),
             "failedRunsBreaking must map rule kinds to counts"),
            # EV-06: the QAOA fields `report` prints.
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["means"].update(groundStateFeasible=1e307),
             "means.groundStateFeasible must be from 0 to 1"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["means"].update(groundStateProbability=-3.0),
             "means.groundStateProbability must be from 0 to 1"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["means"].update(feasibleShotFraction=1.5),
             "means.feasibleShotFraction must be from 0 to 1"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["means"].update(cx=-1.0), "means.cx is negative"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["means"].update(logicalDepthEstimate=-1.0),
             "means.logicalDepthEstimate is negative"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(bitstringCoverage=[0.5, 1e307]),
             "ranges.bitstringCoverage must run from low to high within 0 to 1"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(qubits=[-5, -1]),
             "ranges.qubits: must be an integer"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(qubits=[6, 5]),
             "ranges.qubits must run from low to high"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(distinctBitstrings=[True, True]),
             "ranges.distinctBitstrings: must be an integer"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(qubits=[5]), "ranges.qubits must be a pair"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s.update(means=[]), "means and ranges must be objects"),
            # Mutation check of the verification of 4b29f85: the selector refuses a family that is not a
            # string too, but without naming the solver.
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s.update(family=7),
             "needs a status (measured, refused or unavailable) and a family"),
            ("assignment-small", "greedy", lambda s: s.update(refusedRuns=-1), "refusedRuns: must be an integer"),
            # F4 of the verification of 4b29f85, which its reproducer rated P2: the README promised the
            # types and ranges `bench` writes for every statistic, and these five were unchecked.
            ("assignment-small", "greedy", lambda s: s["gap"].update(max="big"), "gap.max: must be a number"),
            ("assignment-small", "greedy", lambda s: s["gap"].update(n=-1), "gap.n: must be an integer"),
            ("assignment-medium", "greedy", lambda s: s["gap"].update(n=0),
             "gap.n must run from the optimal runs (and 1) to the feasible runs"),
            ("assignment-medium", "simulated-annealing", lambda s: s["gap"].update(n=s["feasible"] + 1),
             "gap.n must run from the optimal runs (and 1) to the feasible runs"),
            ("assignment-medium", "greedy+local-search", lambda s: s.update(optimalHits=2),
             "gap.n must run from the optimal runs (and 1) to the feasible runs"),
            ("assignment-small", "greedy", lambda s: s.update(gap=None), "optimal runs need a gap"),
            ("assignment-small", "greedy", lambda s: s.update(provenInfeasibleRuns="ten"),
             "provenInfeasibleRuns: must be an integer"),
            ("assignment-small", "greedy", lambda s: s.update(cpuMsMean=-5.0), "cpuMsMean is negative"),
            ("assignment-small", "greedy", lambda s: s.update(cpuMsMean="fast"), "cpuMsMean: must be a number"),
            ("assignment-small", "greedy", lambda s: s.update(cpuMsMean=None), "a measured solver needs wallMs and cpuMsMean"),
            ("assignment-small", "greedy", lambda s: s.update(peakKiBFirstInstance=-1.0), "peakKiBFirstInstance is negative"),
            ("assignment-small", "greedy", lambda s: s.update(peakKiBFirstInstance="x"),
             "peakKiBFirstInstance: must be a number"),
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s.update(provenInfeasibleRuns=1),
             "status 'refused', but a solver not measured has no runs, proven-infeasible runs"),
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s.update(cpuMsMean=1.0),
             "status 'refused', but a solver not measured has no runs, proven-infeasible runs, wallMs, cpuMsMean"),
            # Verification of 5e86870 (EV10-01): every status case gave the solver wallMs too, and no case
            # reached the coverage bound's floor, a coverage that is not a number, or ranges that are not an object.
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s.update(runs=1),
             "status 'refused', but a solver not measured has no runs"),
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s.update(status="unavailable", runs=1),
             "status 'unavailable', but a solver not measured has no runs"),
            ("assignment-medium", "qaoa-simulated-p1",
             lambda s: s.update(gap={"mean": 0.0, "max": 0.0, "ci95": [0.0, 0.0], "n": 1}),
             "gap.n must run from the optimal runs (and 1) to the feasible runs"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(bitstringCoverage=[-0.5, 0.5]),
             "ranges.bitstringCoverage must run from low to high within 0 to 1"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(bitstringCoverage=["a", "b"]),
             "ranges.bitstringCoverage: must be a number"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s.update(ranges=[]), "means and ranges must be objects"),
            # EV10-05: contradictions `bench` cannot write, and the candidate's own refusals, which named no
            # suite or solver.
            ("schedule-12", "cp-sat", lambda s: s["wallMs"].update(p50=5000.0, p95=1.0), "wallMs.p50 exceeds wallMs.p95"),
            ("assignment-medium", "simulated-annealing", lambda s: s["gap"].update(ci95=[0.5, 0.1]),
             "gap.ci95 must run from low to high"),
            ("assignment-small", "greedy", lambda s: s["gap"].update(mean=-0.5), "gap.mean must run from 0 to gap.max"),
            ("assignment-small", "greedy", lambda s: s.update(family="exotic"), "family must be one of"),
            # EV10-04: only the figures `report` prints were checked, so these ranges and means passed.
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(cx=[-9, -1]), "ranges.cx: must be an integer"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(evaluations=[120.5, 321]),
             "ranges.evaluations: must be an integer"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(groundStateProbability=[7.0, 9.0]),
             "ranges.groundStateProbability must run from low to high within 0 to 1"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(feasibleShotFraction=[5.0, 6.0]),
             "ranges.feasibleShotFraction must run from low to high within 0 to 1"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(groundStateFeasible=[True, False]),
             "ranges.groundStateFeasible must run from low to high within 0 to 1"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(groundStateFeasible=[1, 1]),
             "ranges.groundStateFeasible must be a pair of booleans"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["means"].update(bitstringCoverage=1.5),
             "means.bitstringCoverage must be from 0 to 1"),
            ("assignment-small", "parallel-tempering", lambda s: s["means"].update(quboVariables=-1.0),
             "means.quboVariables is negative"),
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s["ranges"].update(quboVariables=[30, 25]),
             "ranges.quboVariables must run from low to high, from at least 0"),
            # Verification of 63d89e4 (TS13-07): this case sat 1.0 below the floor; it is one float below now.
            ("schedule-12", "cp-sat", lambda s: s["ranges"].update(lowerBoundRatio=[-5e-324, 2.0]),
             "ranges.lowerBoundRatio must run from low to high, from at least 0"),
            ("schedule-12", "cp-sat", lambda s: s["ranges"].update(lowerBoundRatio=[3.0, 2.0]),
             "ranges.lowerBoundRatio must run from low to high, from at least 0"),
            ("schedule-12", "cp-sat", lambda s: s["means"].update(lowerBoundRatio="x"), "means.lowerBoundRatio: must be a number"),
            ("schedule-30", "sgs-annealing", lambda s: s["ranges"].update(lowerBoundRatio=["a", 1.0]),
             "ranges.lowerBoundRatio: must be a number"),
            # Test-strength lens of the verification of 5e86870: an unknown status on a solver that holds no
            # runs, times or gap (TS-02), the fields of a solver that was refused (TS-05), ranges that are not an
            # object on a classical solver (TS-05), and a range of three values (TS-06).
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s.update(status="bogus"),
             "needs a status (measured, refused or unavailable) and a family"),
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s["means"].update(quboVariables=-1.0),
             "means.quboVariables is negative"),
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s["means"].update(groundStateFeasible=1e307),
             "means.groundStateFeasible must be from 0 to 1"),
            ("assignment-medium", "greedy", lambda s: s.update(ranges=[]), "means and ranges must be objects"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(qubits=[5, 5, 5]),
             "ranges.qubits must be a pair"),
        ]
        for index, (suite, solver, change, what) in enumerate(cases):
            with self.subTest(suite=suite, solver=solver, what=what):
                record = json.loads(EVIDENCE.read_bytes())
                entry = next(s for s in record["suites"] if s["suite"] == suite)
                if solver == "qaoa-simulated-p1" and suite == "assignment-medium":
                    self.assertEqual(entry["solvers"][solver]["status"], "refused")
                change(entry["solvers"][solver])
                says = (f"suite {suite!r}, solver {solver!r}", what)
                # Both commands apply check_record; the CLI is run for the first case and for one status case.
                if index == 0 or what.startswith("status 'refused'"):
                    self.refused_by_both(record, says=says)
                else:
                    self.refused_by_check(record, says=says)
        # Mutation check of the verification of 4b29f85 (T5): only `instances` was tested of the suite counts.
        for key in ("instances", "optimumKnown", "infeasibleInstances"):
            for value in (bench.MAX_RUNS + 1, -1, True):
                with self.subTest(key=key, value=value):
                    record = json.loads(EVIDENCE.read_bytes())
                    record["suites"][0][key] = value
                    self.refused_by_check(record, says=(f"suite 'assignment-small': {key}: must be an integer",))
        # EV10-05: an instance is proven optimal, proven infeasible or neither, never both.
        for counts in ({"optimumKnown": 11}, {"infeasibleInstances": 11}, {"optimumKnown": 10, "infeasibleInstances": 1}):
            with self.subTest(counts=counts):
                record = json.loads(EVIDENCE.read_bytes())
                record["suites"][0].update(counts)
                self.refused_by_check(record, says=("suite 'assignment-small': optimumKnown and infeasibleInstances "
                                                    "exceed instances",))
        # At the bound, every instance proven optimal or infeasible. (assignment-small's gaps count 10 optimal
        # instances, so since 79a47a0 its counts cannot drop to 6 and 4; schedule-30 has one instance left.)
        record = json.loads(EVIDENCE.read_bytes())
        entry = next(suite for suite in record["suites"] if suite["suite"] == "schedule-30")
        self.assertEqual((entry["instances"], entry["optimumKnown"], entry["infeasibleInstances"]), (10, 9, 0))
        entry.update(infeasibleInstances=1)
        self.assertIs(bench.check_record(record), record)

    def test_records_bench_writes_are_accepted_at_their_edges(self):
        """Mutation check of the verification of 4b29f85 (T1, T6): no test accepted a record with an
        unavailable solver, which is what a host without OR-Tools (such as CI) records for CP-SAT, nor a
        count of exactly 10**12, so refusing either one failed no test."""
        record = json.loads(EVIDENCE.read_bytes())
        suites = {entry["suite"]: entry for entry in record["suites"]}
        for name, rows in (("schedule-12", [row("unavailable", 0.01) for _ in range(10)]),
                           ("schedule-30", [row("refused", 0.01), *[row("unavailable", 0.01) for _ in range(9)]])):
            summary = bench._summary(rows, 1)
            summary["family"] = "classical-exact"
            self.assertEqual((summary["status"], summary["runs"], summary["wallMs"]), ("unavailable", 0, None))
            suites[name]["solvers"]["cp-sat"] = summary
        self.assertIs(bench.check_record(record), record)
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "r.json"
            path.write_text(json.dumps(record))
            report = self.fiqr("report", "--evidence", str(path))
            self.assertEqual(report.returncode, 0, report.stderr)
            self.assertIn("| cp-sat | classical-exact | unavailable |", report.stdout)
            chosen = self.fiqr("select", "--evidence", str(path), "--suite", "schedule-12", "--max-ms", "1000",
                               "--min-feasibility", "0.5")
            self.assertEqual(chosen.returncode, 0, chosen.stderr)
            self.assertEqual(json.loads(chosen.stdout)["rejected"]["cp-sat"], "not available on this host")
        # The largest count the README allows, in instances, runs and refused runs. (Since 79a47a0 a solver's
        # runs are bounded by the suite's instances, and a refused solver is refused on every instance.)
        record = json.loads(EVIDENCE.read_bytes())
        suites = {entry["suite"]: entry for entry in record["suites"]}
        suites["assignment-small"]["instances"] = bench.MAX_RUNS
        suites["assignment-small"]["solvers"]["greedy"].update(runs=bench.MAX_RUNS, feasible=bench.MAX_RUNS)
        suites["assignment-medium"]["instances"] = bench.MAX_RUNS
        suites["assignment-medium"]["solvers"]["qaoa-simulated-p1"]["refusedRuns"] = bench.MAX_RUNS
        self.assertIs(bench.check_record(record), record)
        # Verification of 5e86870 (EV10-04): the means and ranges at their edges. A QAOA run's ground state
        # may break the budget on every instance, or on none, and a share may be 0 or 1.
        record = json.loads(EVIDENCE.read_bytes())
        suites = {entry["suite"]: entry for entry in record["suites"]}
        qaoa = suites["assignment-small"]["solvers"]["qaoa-simulated-p1"]
        for span in ([False, False], [False, True], [True, True]):
            with self.subTest(groundStateFeasible=span):
                # Since 79a47a0 each mean lies within its range, so the two move together.
                qaoa["ranges"].update(groundStateFeasible=span, bitstringCoverage=[0.0, 1.0], cx=[0, 0],
                                      feasibleShotFraction=[0.0, 0.0], logicalDepthEstimate=[0, 0])
                qaoa["means"].update(groundStateFeasible=sum(span) / 2, feasibleShotFraction=0.0, logicalDepthEstimate=0.0,
                                     cx=0.0)
                suites["schedule-12"]["solvers"]["cp-sat"]["ranges"].update(lowerBoundRatio=[0.0, 0.0])
                suites["schedule-12"]["solvers"]["cp-sat"]["means"].update(lowerBoundRatio=0.0)
                self.assertIs(bench.check_record(record), record)

    def test_a_string_that_is_not_text_is_refused_by_both(self):
        """Verification of 4b29f85 (EV-02): a lone surrogate passed check_record, and then whichever command
        printed it failed with a codec error (exit 2, not "malformed") while the other exited 0."""
        changes = {"command": lambda r: r.update(command="\ud800"),
                   "params": lambda r: r["suites"][0]["solvers"]["greedy"]["params"].update(note="\ud800"),
                   "suite name": lambda r: r["suites"][1].update(suite="assignment-medium\ud800"),
                   "a key": lambda r: r["environment"].update({"\udcff": 1})}
        for name, change in changes.items():
            with self.subTest(field=name):
                record = json.loads(EVIDENCE.read_bytes())
                change(record)
                self.refused_by_both(record, says=("lone surrogate",))

    def test_the_record_check_reads_each_suite_once(self):
        """Verification of 4b29f85 (EV-01): check_record looked each suite up by name, scanning every suite, so a
        4 MiB record of 58,871 suites took about 3 minutes, and a malformed one of 103,543 suites about 8 minutes."""
        record = json.loads(EVIDENCE.read_bytes())
        with mock.patch.object(portfolio, "_suite", wraps=portfolio._suite) as lookup:
            bench.check_record(record)
        self.assertEqual(lookup.call_count, 0)
        record["suites"] += [{"suite": f"s{index}", "size": {}, "solvers": {}, "instances": 0, "optimumKnown": 0,
                              "infeasibleInstances": 0} for index in range(40_000)]
        started = time.perf_counter()
        bench.check_record(record)
        self.assertLess(time.perf_counter() - started, 15.0)
        # Verification of 79a47a0 (E-R11-05): a missing count was read as 0 and reported as an excess.
        del record["suites"][-1]["instances"]
        started = time.perf_counter()
        self.refused_by_check(record, says=("suite 's39999': instances: must be an integer",))
        self.assertLess(time.perf_counter() - started, 15.0)
        record = json.loads(EVIDENCE.read_bytes())
        record["suites"].append(dict(record["suites"][0]))
        self.refused_by_check(record, says=("suite 'assignment-small': two suites have this name",))
        # Test-strength lens of the verification of 5e86870 (TS-07): a scan of all suites for each suite,
        # without the lookup above, was caught only by the 15 s bound, with about a 2x margin. The number of
        # passes over the suite list does not depend on how many suites there are.
        class Counted(list):
            passes = 0

            def __iter__(self):
                Counted.passes += 1
                return super().__iter__()

        passes = []
        for extra in (0, 500):
            record = json.loads(EVIDENCE.read_bytes())
            record["suites"] = Counted(record["suites"] + [{"suite": f"s{index}", "size": {}, "solvers": {},
                                                             "instances": 0, "optimumKnown": 0,
                                                             "infeasibleInstances": 0} for index in range(extra)])
            Counted.passes = 0
            bench.check_record(record)
            passes.append(Counted.passes)
        self.assertEqual(passes[0], passes[1])
        self.assertLess(passes[1], 10)

    def test_gap_figures_lie_from_zero_to_the_largest_gap(self):
        """Verification of 79a47a0 (E-R11-01, TS11-08): gap.max was only a number and ci95 only in order, so a
        negative gap.max, a mean above it, or an interval below 0 or above it passed both commands.

        Verification of ed80f0c (test strength): the cases stepped 1e-12 past each bound, so a tolerance
        below that step passed. Each now steps one float past it."""
        def gap(mean, top, low, high):
            return lambda s: s.update(gap={"mean": mean, "max": top, "ci95": [low, high], "n": s["gap"]["n"]})
        refused = [(gap(0.0, -1.0, 0.0, 0.0), "gap.mean must run from 0 to gap.max"),
                   (gap(-5e-324, 0.5, 0.0, 0.1), "gap.mean must run from 0 to gap.max"),
                   (gap(0.6, 0.5, 0.1, 0.4), "gap.mean must run from 0 to gap.max"),
                   (gap(math.nextafter(0.5, 1), 0.5, 0.1, 0.5), "gap.mean must run from 0 to gap.max"),
                   (gap(0.0, 1.0, -5.0, -4.0), "gap.ci95 must lie within 0 to gap.max"),
                   (gap(0.1, 1.0, -5e-324, 0.1), "gap.ci95 must lie within 0 to gap.max"),
                   (gap(0.1, 0.5, 0.0, math.nextafter(0.5, 1)), "gap.ci95 must lie within 0 to gap.max"),
                   (gap(0.1, 0.5, math.nextafter(0.2, 1), 0.2), "gap.ci95 must run from low to high")]
        for change, says in refused:
            with self.subTest(says=says):
                record = json.loads(EVIDENCE.read_bytes())
                entry = next(suite for suite in record["suites"] if suite["suite"] == "assignment-medium")
                change(entry["solvers"]["simulated-annealing"])
                self.refused_by_check(record, says=("suite 'assignment-medium', solver 'simulated-annealing'", says))
        for change in (gap(0.0, 0.0, 0.0, 0.0), gap(0.5, 0.5, 0.5, 0.5), gap(0.2, 0.5, 0.0, 0.5), gap(0.4, 0.5, 0.1, 0.3)):
            record = json.loads(EVIDENCE.read_bytes())
            entry = next(suite for suite in record["suites"] if suite["suite"] == "assignment-medium")
            change(entry["solvers"]["simulated-annealing"])
            self.assertIs(bench.check_record(record), record)

    def test_bench_keeps_its_gap_figures_and_means_within_what_they_summarise(self):
        """Verification of 79a47a0 (E-R11-01): the check now holds the gap figures to [0, gap.max] and each mean
        to its range, but the mean of three gaps of 0.1 is 0.10000000000000002, above them, and a gap a
        rounding step below a proven optimum was recorded as negative. `bench` would have written records
        its own check refuses."""
        self.assertEqual(statistics.fmean([0.1] * 3), 0.10000000000000002)
        self.assertEqual(bench.relative_gap(1.0 - 1e-10, 1.0), 0.0)
        self.assertEqual(bench.relative_gap(1.5, 1.0), 0.5)
        with self.assertRaises(AssertionError):
            bench.relative_gap(1.0 - 1e-8, 1.0)
        rows = [row("feasible", 1.0, gap=0.1, extra={"groundStateProbability": 0.2}) for _ in range(3)]
        summary = bench._summary(rows, 1)
        self.assertEqual(summary["gap"], {"mean": 0.1, "max": 0.1, "ci95": [0.1, 0.1], "n": 3})
        self.assertEqual((summary["means"], summary["ranges"]),
                         ({"groundStateProbability": 0.2}, {"groundStateProbability": [0.2, 0.2]}))
        self.assertIs(type(summary["means"]["groundStateProbability"]), float)
        mixed = bench._summary([row("feasible", 1.0, gap=0.0, extra={"groundStateFeasible": value})
                                for value in (True, False, True, True)], 1)
        self.assertEqual((mixed["means"], mixed["ranges"]), ({"groundStateFeasible": 0.75},
                                                             {"groundStateFeasible": [False, True]}))

    def test_a_solver_s_counts_agree_with_its_suite(self):
        """Verification of 79a47a0 (E-R11-02): the counts were compared only with each other, so runs of 1000
        in a suite of 10 instances passed both commands and `select` admitted the solver on them."""
        def unavailable(refused):
            stats = bench._summary([row("refused", 0.01) for _ in range(refused)] +
                                   [row("unavailable", 0.01) for _ in range(10 - refused)], 1)
            stats["family"] = "classical-exact"
            return lambda s: (s.clear(), s.update(stats))
        cases = [
            ("assignment-small", "greedy", lambda s: s.update(runs=1000, feasible=1000),
             "runs, provenInfeasibleRuns and refusedRuns exceed the suite's instances"),
            ("assignment-small", "greedy", lambda s: s.update(refusedRuns=1),
             "runs, provenInfeasibleRuns and refusedRuns exceed the suite's instances"),
            ("schedule-30", "critical-path-sgs", lambda s: s.update(runs=9, feasible=9, provenInfeasibleRuns=1),
             "provenInfeasibleRuns exceeds the suite's infeasibleInstances"),
            ("assignment-small", "greedy", lambda s: s.update(runs=0, feasible=0, optimalHits=0, gap=None, refusedRuns=10),
             "a measured solver needs a run"),
            ("assignment-medium", "qaoa-simulated-p1", lambda s: s.update(refusedRuns=9),
             "a refused solver must have been refused on every instance"),
            ("assignment-medium", "greedy", lambda s: s.update(failedRunsBreaking={"no assignment": 8}),
             "failedRunsBreaking counts fewer than the failed runs"),
            ("assignment-medium", "greedy", lambda s: s.update(failedRunsBreaking={"no assignment": 9, "budget": 0}),
             "failedRunsBreaking.budget must be at least 1"),
            # Verification of 63d89e4 (TS13-07): these cases sat 0.5 past the range; they are one float past it.
            ("assignment-small", "qaoa-simulated-p1",
             lambda s: s["means"].update(qubits=math.nextafter(s["ranges"]["qubits"][1], math.inf)),
             "means.qubits lies outside ranges.qubits"),
            ("assignment-small", "qaoa-simulated-p1",
             lambda s: s["means"].update(qubits=math.nextafter(s["ranges"]["qubits"][0], -math.inf)),
             "means.qubits lies outside ranges.qubits"),
            ("schedule-12", "cp-sat",
             lambda s: s["means"].update(lowerBoundRatio=math.nextafter(s["ranges"]["lowerBoundRatio"][1], math.inf)),
             "means.lowerBoundRatio lies outside ranges.lowerBoundRatio"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].update(groundStateFeasible=[True, True]) or
             s["means"].update(groundStateFeasible=0.5), "means.groundStateFeasible lies outside ranges.groundStateFeasible"),
            ("assignment-small", "qaoa-simulated-p1", lambda s: s["ranges"].pop("cx"), "means and ranges must name the same figures"),
            ("assignment-small", "simulated-annealing", lambda s: s["ranges"].pop("quboVariables"),
             "means and ranges must name the same figures"),
        ]
        for suite, solver, change, says in cases:
            with self.subTest(suite=suite, solver=solver, says=says):
                record = json.loads(EVIDENCE.read_bytes())
                entry = next(s for s in record["suites"] if s["suite"] == suite)
                change(entry["solvers"][solver])
                self.refused_by_check(record, says=(f"suite {suite!r}, solver {solver!r}", says))
        # An unavailable solver refused on some instances but not all is accepted; on all, it is recorded as refused.
        record = json.loads(EVIDENCE.read_bytes())
        entry = next(s for s in record["suites"] if s["suite"] == "schedule-12")
        unavailable(9)(entry["solvers"]["cp-sat"])
        self.assertEqual(entry["solvers"]["cp-sat"]["status"], "unavailable")
        self.assertIs(bench.check_record(record), record)
        entry["solvers"]["cp-sat"]["refusedRuns"] = 10
        self.refused_by_check(record, says=("an unavailable solver cannot have been refused on every instance",))
        # gap.n at most the instances proven optimal.
        record = json.loads(EVIDENCE.read_bytes())
        entry = next(s for s in record["suites"] if s["suite"] == "schedule-30")
        self.assertEqual((entry["optimumKnown"], entry["solvers"]["cp-sat"]["gap"]["n"]), (9, 9))
        entry["optimumKnown"] = 8
        self.refused_by_check(record, says=("solver 'cp-sat'", "gap.n exceeds the suite's optimumKnown"))
        # One case through both commands.
        record = json.loads(EVIDENCE.read_bytes())
        record["suites"][0]["solvers"]["greedy"].update(runs=1000, feasible=1000)
        self.refused_by_both(record, says=("exceed the suite's instances",))

    def test_every_count_and_failed_run_breakdown_is_required(self):
        """Verification of 79a47a0 (E-R11-05, TS11-05): a missing suite count was read as 0, and a missing
        provenInfeasibleRuns or failedRunsBreaking was not noticed."""
        for key in ("instances", "optimumKnown", "infeasibleInstances"):
            with self.subTest(key=key):
                record = json.loads(EVIDENCE.read_bytes())
                del record["suites"][2][key]
                self.refused_by_check(record, says=(f"suite 'schedule-12': {key}: must be an integer",))
        for key, says in (("provenInfeasibleRuns", "provenInfeasibleRuns: must be an integer"),
                          ("failedRunsBreaking", "failedRunsBreaking must map rule kinds to counts"),
                          ("refusedRuns", "refusedRuns: must be an integer")):
            with self.subTest(key=key):
                record = json.loads(EVIDENCE.read_bytes())
                del record["suites"][0]["solvers"]["greedy"][key]
                self.refused_by_check(record, says=("solver 'greedy'", says))

    def test_every_per_instance_count_and_share_is_typed(self):
        """Verification of 79a47a0 (E-R11-06, TS11-05): dropping quboVariables or logicalDepthEstimate from
        COUNTS, any() for all() in the boolean check, or letting a share rise past 1 by a little, passed.

        Verification of ed80f0c (test strength): the cases were read from bench.COUNTS, so a figure dropped
        from it dropped its case too, and the shares stepped 1e-7 past 1. The figures are now named here,
        and each share steps one float past 1."""
        counts = {"qubits", "distinctBitstrings", "quboVariables", "cx", "logicalDepthEstimate", "evaluations"}
        self.assertEqual(bench.COUNTS, counts)
        self.assertEqual(bench.SHARES, {"groundStateProbability", "groundStateFeasible", "feasibleShotFraction",
                                        "bitstringCoverage"})
        owners = {"quboVariables": "simulated-annealing"}
        record = json.loads(EVIDENCE.read_bytes())
        small = record["suites"][0]["solvers"]
        self.assertTrue(all(key in small[owners.get(key, "qaoa-simulated-p1")]["ranges"] for key in counts))
        for key in sorted(counts):
            with self.subTest(key=key):
                record = json.loads(EVIDENCE.read_bytes())
                stats = record["suites"][0]["solvers"][owners.get(key, "qaoa-simulated-p1")]
                low, high = stats["ranges"][key]
                stats["ranges"][key] = [low + 0.5, high]
                self.refused_by_check(record, says=(f"ranges.{key}: must be an integer",))
        cases = ((lambda s: s["ranges"].update(groundStateFeasible=[True, 1]), "must be a pair of booleans"),
                 (lambda s: s["ranges"].update(groundStateFeasible=[0, 1]), "must be a pair of booleans"),
                 (lambda s: s["ranges"].update(bitstringCoverage=[0.5, math.nextafter(1.0, 2)]), "within 0 to 1"),
                 (lambda s: s["means"].update(groundStateProbability=math.nextafter(1.0, 2)), "must be from 0 to 1"))
        for change, says in cases:
            with self.subTest(says=says):
                record = json.loads(EVIDENCE.read_bytes())
                change(record["suites"][0]["solvers"]["qaoa-simulated-p1"])
                self.refused_by_check(record, says=(says,))

    def test_zero_times_and_equal_percentiles_are_accepted_and_a_step_out_of_order_is_not(self):
        """Verification of 79a47a0 (TS11-06): cpuMsMean 0.0 (a coarse process clock), peakKiBFirstInstance 0.0
        and p50 == p95 (one instance) are values `bench` can write, and no case accepted them; the order
        checks were pinned only by wide inversions.

        Verification of ed80f0c (test strength): the cases stepped 1e-9 or 1e-12 out of order, so a tolerance
        below that step passed. Each now steps one float."""
        for change in (lambda s: s.update(cpuMsMean=0.0), lambda s: s.update(peakKiBFirstInstance=0.0),
                       lambda s: s.update(wallMs={"p50": 1.5, "p95": 1.5}), lambda s: s.update(wallMs={"p50": 0.0, "p95": 0.0})):
            record = json.loads(EVIDENCE.read_bytes())
            change(record["suites"][0]["solvers"]["greedy"])
            self.assertIs(bench.check_record(record), record)
        cases = ((lambda s: s.update(wallMs={"p50": math.nextafter(1.5, 2), "p95": 1.5}), "wallMs.p50 exceeds wallMs.p95"),
                 (lambda s: s.update(cpuMsMean=-5e-324), "cpuMsMean is negative"),
                 (lambda s: s.update(peakKiBFirstInstance=-5e-324), "peakKiBFirstInstance is negative"),
                 (lambda s: s.update(wallMs={"p50": -5e-324, "p95": 0.0}), "wallMs needs p50 and p95 of at least 0"))
        for change, says in cases:
            with self.subTest(says=says):
                record = json.loads(EVIDENCE.read_bytes())
                change(record["suites"][0]["solvers"]["greedy"])
                self.refused_by_check(record, says=(says,))

    def test_a_record_written_without_or_tools_is_accepted_by_both(self):
        """Verification of 79a47a0 (TS11-01): on a host without OR-Tools (CI), bench writes schedule suites
        with no proven optimum, so the heuristics are feasible with no gap. No test read such a record, and
        refusing every feasible solver without a gap passed."""
        blocked = {"ortools": None, "ortools.sat": None, "ortools.sat.python": None}
        with mock.patch.dict(sys.modules, blocked):
            written = {name: bench._schedule_suite(name, {"jobs": 5}, range(10), 0, 1.0)
                       for name in ("schedule-12", "schedule-30")}
        for suite in written.values():
            self.assertEqual((suite["optimumKnown"], suite["solvers"]["cp-sat"]["status"]), (0, "unavailable"))
            heuristic = suite["solvers"]["critical-path-sgs"]
            self.assertEqual((heuristic["gap"], heuristic["optimalHits"]), (None, 0))
            self.assertGreater(heuristic["feasible"], 0)
        record = json.loads(EVIDENCE.read_bytes())
        record["suites"] = [written.get(suite["suite"], suite) for suite in record["suites"]]
        self.assertIs(bench.check_record(record), record)
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "r.json"
            path.write_text(json.dumps(record))
            report = self.fiqr("report", "--evidence", str(path))
            self.assertEqual(report.returncode, 0, report.stderr)
            self.assertIn("| cp-sat | classical-exact | unavailable |", report.stdout)
            chosen = self.fiqr("select", "--evidence", str(path), "--suite", "schedule-12", "--max-ms", "100000",
                               "--min-feasibility", "0.1")
            self.assertEqual(chosen.returncode, 0, chosen.stderr)
            chosen = json.loads(chosen.stdout)
            self.assertEqual(chosen["rejected"]["cp-sat"], "not available on this host")
            self.assertIn(chosen["selected"], ("critical-path-sgs", "sgs-annealing"))

    def test_a_control_character_in_a_string_is_refused_by_both(self):
        """Verification of 79a47a0 (E-R11-04): `report` printed control characters raw, so a suite name holding
        an escape sequence or a line break reached the terminal and the Markdown table."""
        changes = {"suite name": lambda r: r["suites"][1].update(suite="assignment-medium\x1b[2J"),
                   "command": lambda r: r.update(command="python3\n| injected | row |"),
                   "params": lambda r: r["suites"][0]["solvers"]["greedy"]["params"].update(note="\x9b31m"),
                   "a key": lambda r: r["environment"].update({"tab\there": 1}),
                   "delete": lambda r: r["environment"].update(system="Linux\x7f")}
        for name, change in changes.items():
            with self.subTest(field=name):
                record = json.loads(EVIDENCE.read_bytes())
                change(record)
                self.refused_by_both(record, says=("a control character",))

    def test_the_suite_names_are_compared_a_bounded_number_of_times(self):
        """Verification of 79a47a0 (TS11-02): the pass count missed a scan of the names seen so far, which a
        list in place of the set makes quadratic. Here comparisons of suite names stay linear in the suites."""
        class Name(str):
            compared = 0
            __hash__ = str.__hash__

            def __eq__(self, other):
                Name.compared += 1
                return str.__eq__(self, other)

        compared = []
        for extra in (300, 600):
            record = json.loads(EVIDENCE.read_bytes())
            record["suites"] += [{"suite": Name(f"s{index}"), "size": {}, "solvers": {}, "instances": 0,
                                  "optimumKnown": 0, "infeasibleInstances": 0} for index in range(extra)]
            Name.compared = 0
            bench.check_record(record)
            compared.append(Name.compared)
        self.assertLessEqual(compared[1], 2 * compared[0] + 8, compared)
        self.assertLess(compared[1], 4 * 600, compared)

    def test_select_refuses_a_number_that_is_not_finite_in_a_field_it_does_not_read(self):
        """`select` ranked from a record holding 1e400 in a confidence interval; `report` refused it."""
        record = json.loads(EVIDENCE.read_bytes())
        record["suites"][0]["solvers"]["greedy"]["gap"]["ci95"][1] = "far"
        text = json.dumps(record)
        self.assertEqual(text.count('"far"'), 1)
        self.refused_by_both(record, text.replace('"far"', "1e400"))
        huge = json.loads(EVIDENCE.read_bytes())
        huge["suites"][0]["solvers"]["greedy"]["peakKiBFirstInstance"] = 10 ** 400
        self.refused_by_both(huge)


    def test_a_mean_a_rounding_step_below_its_values_is_raised_to_them(self):
        """Verification of ed80f0c (EV12-01): the mean of three 0.7s is 0.6999999999999998, below them, and
        only a mean above its values was tested, so `_within` without its floor passed."""
        self.assertEqual(statistics.fmean([0.7] * 3), 0.6999999999999998)
        rows = [row("feasible", 1.0, gap=0.7, extra={"groundStateProbability": 0.7}) for _ in range(3)]
        summary = bench._summary(rows, 1)
        self.assertEqual(summary["gap"], {"mean": 0.7, "max": 0.7, "ci95": [0.7, 0.7], "n": 3})
        self.assertEqual((summary["means"], summary["ranges"]),
                         ({"groundStateProbability": 0.7}, {"groundStateProbability": [0.7, 0.7]}))

    def test_proven_infeasible_runs_count_against_the_instances(self):
        """Verification of ed80f0c (EV12-01): no case had runs and proven-infeasible runs that exceed the
        suite's instances only together, so leaving provenInfeasibleRuns out of the sum passed."""
        record = json.loads(EVIDENCE.read_bytes())
        entry = next(s for s in record["suites"] if s["suite"] == "schedule-30")
        entry["infeasibleInstances"] = 1
        stats = entry["solvers"]["critical-path-sgs"]
        self.assertEqual((entry["instances"], stats["runs"], stats["refusedRuns"]), (10, 10, 0))
        self.assertIs(bench.check_record(record), record)
        stats["provenInfeasibleRuns"] = 1
        self.refused_by_check(record, says=("solver 'critical-path-sgs'",
                                            "runs, provenInfeasibleRuns and refusedRuns exceed the suite's instances"))

    def test_a_measured_solver_with_only_proven_infeasible_runs_is_accepted(self):
        """Verification of ed80f0c (EV12-01): when every instance of a suite is proven infeasible (the
        verification found one with `bench --quick --seed 5153`), `bench` records each solver as measured
        with no trial, only proven-infeasible runs. No case held one, so requiring a trial passed."""
        record = json.loads(EVIDENCE.read_bytes())
        entry = next(s for s in record["suites"] if s["suite"] == "schedule-12")
        entry.update(optimumKnown=0, infeasibleInstances=entry["instances"])
        for name, stats in entry["solvers"].items():
            rows = [row("infeasible", 2.0, family=stats["family"], params=stats["params"], rejected={"infeasible": 1},
                        provenInfeasible=True) for _ in range(entry["instances"])]
            entry["solvers"][name] = bench._summary(rows, record["seed"])
        stats = entry["solvers"]["cp-sat"]
        self.assertEqual((stats["status"], stats["runs"], stats["provenInfeasibleRuns"], stats["gap"]),
                         ("measured", 0, 10, None))
        self.assertIs(bench.check_record(record), record)
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "r.json"
            path.write_text(json.dumps(record))
            report = self.fiqr("report", "--evidence", str(path))
        self.assertEqual(report.returncode, 0, report.stderr)
        self.assertIn("proven infeasible 10.", report.stdout)
        self.assertIn("| cp-sat | classical-exact | 0/0 | 0 | – |", report.stdout)

    def test_qaoa_figures_are_all_present_or_all_absent(self):
        """Verification of ed80f0c (EV12-02): the README counts QAOA's figures among those `report` needs,
        yet a measured QAOA solver without them, or without one, passed, and `report` left it out of its
        QAOA table. A QAOA solver refused on every instance keeps only the QUBO size it was refused for."""
        says = ("QAOA's figures must be all present or all absent: present for a measured "
                "quantum-simulation solver, and absent for every other")

        qaoa = {"groundStateProbability", "groundStateFeasible", "feasibleShotFraction", "distinctBitstrings",
                "bitstringCoverage", "qubits", "cx", "logicalDepthEstimate", "evaluations"}
        self.assertEqual(bench.QAOA, qaoa)

        def drop(*keys):
            return lambda s: [s[part].pop(key) for part in ("means", "ranges") for key in keys]
        cases = [("qaoa-simulated-p1", drop(*sorted(qaoa))),
                 ("qaoa-simulated-p1-cvar", lambda s: (s.pop("means"), s.pop("ranges"))),
                 ("qaoa-simulated-p2", drop("cx")),
                 ("greedy", lambda s: s.update(means={"cx": 1.0}, ranges={"cx": [1, 1]}))]
        for index, (solver, change) in enumerate(cases):
            with self.subTest(solver=solver):
                record = json.loads(EVIDENCE.read_bytes())
                change(record["suites"][0]["solvers"][solver])
                if index == 1:
                    self.refused_by_both(record, says=(f"solver {solver!r}", says))
                else:
                    self.refused_by_check(record, says=(f"solver {solver!r}", says))
        record = json.loads(EVIDENCE.read_bytes())
        refused = next(s for s in record["suites"] if s["suite"] == "assignment-medium")["solvers"]["qaoa-simulated-p1"]
        self.assertEqual((refused["status"], set(refused["means"]), set(refused["ranges"])),
                         ("refused", {"quboVariables"}, {"quboVariables"}))
        measured = record["suites"][0]["solvers"]["qaoa-simulated-p1"]
        self.assertEqual(set(measured["means"]), qaoa)
        self.assertIs(bench.check_record(record), record)

    def test_a_format_or_separator_character_is_refused_by_both(self):
        """Verification of ed80f0c (EV12-04): the check refused control characters only, so a right-to-left
        override reordered a printed row and a line separator broke one. Other text outside ASCII is read."""
        changes = {"right-to-left override": lambda r: r["suites"][1].update(suite="assignment-medium\u202e"),
                   "line separator": lambda r: r.update(command="python3\u2028| injected | row |"),
                   "paragraph separator": lambda r: r["suites"][0]["solvers"]["greedy"]["params"].update(note="a\u2029b"),
                   "zero-width space in a key": lambda r: r["environment"].update({"zero\u200bwidth": 1}),
                   "byte order mark": lambda r: r["environment"].update(system="Linux\ufeff")}
        for name, change in changes.items():
            with self.subTest(field=name):
                record = json.loads(EVIDENCE.read_bytes())
                change(record)
                self.refused_by_both(record, says=("a Unicode format character or a line or paragraph separator",))
        # Verification of 63d89e4 (TS13-02): the accepted text held no combining mark or space separator, so
        # refusing those (Mn, Zs) passed. Arabic with its vowel marks, a decomposed é and a no-break or an
        # ideographic space are read.
        for text in ("\u062d\u0644 \u062c\u0634\u0639 \u2014 greedy, \u00e9", "\u062d\u064e\u0644\u0651",
                     "e\u0301", "a\u00a0b\u3000c"):
            with self.subTest(text=text):
                record = json.loads(EVIDENCE.read_bytes())
                record["suites"][0]["solvers"]["greedy"]["params"]["note"] = text
                self.assertIs(bench.check_record(record), record)

    def test_a_bar_in_a_rule_kind_stays_in_its_cell(self):
        """Verification of ed80f0c (EV12-04): a '|' in a rule kind split its cell, so the row had more cells
        than its header. It is now escaped, and every row keeps the header's cells. (A solver's name is a
        short lowercase identifier and its family one of five, so neither can hold one.)"""
        record = json.loads(EVIDENCE.read_bytes())
        medium = record["suites"][1]["solvers"]
        medium["greedy"]["failedRunsBreaking"] = {"no assignment | 0 | 0.000 (0.000 to 0.000) | 0.01 | 0.01 | none": 9}
        medium["simulated-annealing"]["failedRunsBreaking"] = {"budget|": 4}
        self.assertIs(bench.check_record(record), record)
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "r.json"
            path.write_text(json.dumps(record))
            report = self.fiqr("report", "--evidence", str(path))
        self.assertEqual(report.returncode, 0, report.stderr)
        self.assertIn("| no assignment \\| 0 \\| 0\\.000 \\(0\\.000 to 0\\.000\\) \\| 0\\.01 \\| 0\\.01 \\| none 9 |",
                      report.stdout)
        self.assertIn("| budget\\| 4 |", report.stdout)
        changed = json.loads(EVIDENCE.read_bytes())
        changed["suites"][0]["solvers"]["gr|eedy"] = changed["suites"][0]["solvers"].pop("greedy")
        self.refused_by_check(changed, says=("solver 'gr|eedy'", "short lowercase identifier"))
        table = [line for line in report.stdout.splitlines() if line.startswith("|")]
        self.assertGreater(len(table), 20)
        for line in table:
            self.assertEqual(len(UNESCAPED_BAR.findall(line)), 9, line)

    def test_the_control_ranges_are_refused_from_edge_to_edge(self):
        """Verification of ed80f0c (TS12-02): the control-character cases sat inside the ranges, so dropping
        NUL, \\x1f or \\x9f, or widening a range to '~' or a no-break space, passed. Each edge is a case here."""
        for character in ("\x00", "\x1f", "\x7f", "\x80", "\x9f"):
            with self.subTest(character=character):
                record = json.loads(EVIDENCE.read_bytes())
                record["suites"][0]["solvers"]["greedy"]["params"]["note"] = f"a{character}b"
                self.refused_by_check(record, says=(f"{character!r}, a control character",))
        for character in (" ", "~", "\xa0"):
            with self.subTest(character=character):
                record = json.loads(EVIDENCE.read_bytes())
                record["suites"][0]["solvers"]["greedy"]["params"]["note"] = f"a{character}b"
                self.assertIs(bench.check_record(record), record)

    def test_every_string_report_prints_is_escaped_for_markdown(self):
        """Verification of 63d89e4 (EV13-01): only a '|' in a rule kind was escaped. A backslash before it
        then escaped the backslash and split the cell, and raw HTML in a kind or a suite name added cells
        or rows. Every string `report` prints is escaped now, the command is a code span that a backtick
        cannot close, and a suite's name is a short lowercase identifier."""
        self.assertEqual(UNESCAPED_BAR.findall("a | b \\| c \\\\| d \\\\\\| e"), ["|", "\\\\|"])
        record = json.loads(EVIDENCE.read_bytes())
        medium = record["suites"][1]["solvers"]
        medium["greedy"]["failedRunsBreaking"] = {"budget\\|over": 9}
        medium["simulated-annealing"]["failedRunsBreaking"] = {"<td>FORGED</td></tr><tr><td>x": 4}
        record["command"] = "bench `--quick` <b>x</b>"
        record["seed"] = "<s>1</s>"
        record["environment"].update(cpuCount="<i>4</i>", machine="x86_64 [a](b) *c* ~d~ & e `f`",
                                     implementation="<i>CPython</i>", python="<i>3.12</i>", system="<i>Linux</i>")
        record["optional"] = {"ortools": "<i>9</i>", "qiskit": "<i>2</i>"}
        record["crossCheck"].update(qiskit="<i>2.6</i>")
        record["suites"][0]["size"]["<b>items</b>"] = "<b>3</b>"
        # A name may hold '_', which Markdown reads as emphasis after a '.'.
        record["suites"][0]["suite"] = "a._b_"
        small = record["suites"][0]["solvers"]
        small["g._x_"], small["q._y_"] = small.pop("greedy"), small.pop("qaoa-simulated-p1")
        medium["q._z_"] = medium.pop("qaoa-simulated-p1")
        self.assertIs(bench.check_record(record), record)
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "r.json"
            path.write_text(json.dumps(record))
            report = self.fiqr("report", "--evidence", str(path))
        self.assertEqual(report.returncode, 0, report.stderr)
        self.assertIn("| budget\\\\\\|over 9 |", report.stdout)
        self.assertIn("| \\<td\\>FORGED\\<\\/td\\>\\<\\/tr\\>\\<tr\\>\\<td\\>x 4 |", report.stdout)
        self.assertIn("Recorded with ``bench `--quick` <b>x</b>`` (seed", report.stdout)
        self.assertIn("\\<i\\>Linux\\<\\/i\\> x86\\_64 \\[a\\]\\(b\\) \\*c\\* \\~d\\~ \\& e \\`f\\`, "
                      "\\<i\\>4\\<\\/i\\> CPUs;", report.stdout)
        self.assertIn("Qiskit \\<i\\>2\\.6\\<\\/i\\> `Statevector`", report.stdout)
        self.assertIn("\\<b\\>items\\<\\/b\\> \\<b\\>3\\<\\/b\\>", report.stdout)
        self.assertIn("**a\\.\\_b\\_** (", report.stdout)
        self.assertIn("| g\\.\\_x\\_ | classical-heuristic |", report.stdout)
        self.assertEqual(report.stdout.count("| q\\.\\_y\\_ | "), 2)
        self.assertIn("| q\\.\\_z\\_ | quantum-simulation | refused |", report.stdout)
        # Outside the command's code span, no '<' is left unescaped, and every row keeps its header's cells.
        text = report.stdout.replace("``bench `--quick` <b>x</b>``", "")
        self.assertEqual(re.findall(r"(?<!\\)(?:\\\\)*<", text), [])
        for line in (line for line in report.stdout.splitlines() if line.startswith("|")):
            self.assertEqual(len(UNESCAPED_BAR.findall(line)), 9, line)
        # A command that starts or ends with a backtick is padded inside its fence, as CommonMark asks.
        # Verification of d1cad33 (EV14-04): so is one that starts and ends with a space and is not all
        # spaces, which CommonMark would strip, and an empty one, which would be no span.
        for command, span in (("`a``b`", "``` `a``b` ```"), ("`a``b", "``` `a``b ```"), ("a``b`", "``` a``b` ```"),
                              (" a ", "`  a  `"), ("", "`  `"), (" a", "` a`"), ("a ", "`a `"), ("  ", "`  `"),
                              ("a", "`a`"),
                              # Verification of d1cad33 (TS14-03): a run of backticks only at an end.
                              ("`x", "`` `x ``"), ("x`", "`` x` ``")):
            with self.subTest(command=command):
                record = json.loads(EVIDENCE.read_bytes())
                record["command"] = command
                with tempfile.TemporaryDirectory() as folder:
                    path = pathlib.Path(folder) / "r.json"
                    path.write_text(json.dumps(record))
                    report = self.fiqr("report", "--evidence", str(path))
                self.assertEqual(report.returncode, 0, report.stderr)
                self.assertIn(f"Recorded with {span} (seed", report.stdout)
        for name in ("<b>s</b>", "Assignment-small", "-s", "s s", "s|t", "assignment-small\u034f", "a" * 65, ""):
            with self.subTest(suite=name):
                changed = json.loads(EVIDENCE.read_bytes())
                changed["suites"][0]["suite"] = name
                self.refused_by_check(changed, says=("a suite's name must be a short lowercase identifier: 1 to 64 "
                                                     "characters of a-z, 0-9, '+', '.', '_' and '-', the first a "
                                                     "letter or digit",))
        # Verification of d1cad33 (TS14-08): a name may end in any of its characters.
        for name in ("a", "9", "a" * 64, "schedule-31", "q+._-1", "a.", "a-", "a+", "a_"):
            with self.subTest(suite=name):
                changed = json.loads(EVIDENCE.read_bytes())
                changed["suites"][0]["suite"] = name
                self.assertIs(bench.check_record(changed), changed)

    def test_a_format_or_separator_character_first_in_a_string_is_refused(self):
        """Verification of 63d89e4 (EV13-02): every refused case had the character inside or at the end of
        its string, so a check that skipped each string's first character passed."""
        changes = {"first in a suite name": lambda r: r["suites"][1].update(suite="\u202eassignment-medium"),
                   "first in a key": lambda r: r["environment"].update({"\u200bx": 1}),
                   "a string of one": lambda r: r["suites"][0]["solvers"]["greedy"]["params"].update(note="\u2028")}
        for name, change in changes.items():
            with self.subTest(case=name):
                record = json.loads(EVIDENCE.read_bytes())
                change(record)
                self.refused_by_check(record, says=("a Unicode format character or a line or paragraph separator",))

    def test_qaoa_figures_are_refused_on_any_other_solver(self):
        """Verification of 63d89e4 (EV13-03): QAOA's figures were required of a measured quantum-simulation
        solver but refused on no other, so greedy carrying all nine was printed as a QAOA solver."""
        says = ("QAOA's figures must be all present or all absent: present for a measured "
                "quantum-simulation solver, and absent for every other")
        record = json.loads(EVIDENCE.read_bytes())
        figures = record["suites"][0]["solvers"]["qaoa-simulated-p1"]
        for solver, change in (("greedy", lambda s: s.update(means=dict(figures["means"]), ranges=dict(figures["ranges"]))),
                               ("qaoa-simulated-p1", lambda s: s.update(family="quantum-inspired")),
                               ("qaoa-simulated-p1", lambda s: s.update(family="classical-heuristic"))):
            with self.subTest(solver=solver, change=change):
                changed = json.loads(EVIDENCE.read_bytes())
                change(changed["suites"][0]["solvers"][solver])
                self.refused_by_check(changed, says=(f"solver {solver!r}", says))
        # Verification of 63d89e4 (TS13-04): a quantum-simulation solver that was unavailable, with no runs and
        # no figures, is accepted, as one refused on every instance is.
        unavailable = json.loads(EVIDENCE.read_bytes())
        unavailable["suites"][0]["solvers"]["qaoa-simulated-p1"].update(
            status="unavailable", runs=0, feasible=0, optimalHits=0, provenInfeasibleRuns=0, refusedRuns=0,
            failedRunsBreaking={}, wallMs=None, cpuMsMean=None, gap=None, means={}, ranges={})
        self.assertIs(bench.check_record(unavailable), unavailable)
        # A QAOA solver refused on every instance holds none of them, and is accepted.
        refused = next(s for s in record["suites"] if s["suite"] == "assignment-medium")["solvers"]["qaoa-simulated-p1"]
        self.assertEqual((refused["status"], refused["family"]), ("refused", "quantum-simulation"))
        self.assertFalse(bench.QAOA & refused["means"].keys())
        self.assertIs(bench.check_record(record), record)
        # Verification of d1cad33 (EV14-03): no case gave the figures to a QAOA solver that was not measured,
        # so a check that required them only of measured solvers, and refused them on none, passed.
        for status in ("refused", "unavailable"):
            with self.subTest(status=status):
                changed = json.loads(EVIDENCE.read_bytes())
                medium = next(s for s in changed["suites"] if s["suite"] == "assignment-medium")["solvers"]
                if status == "unavailable":
                    medium["qaoa-simulated-p1"].update(status="unavailable", refusedRuns=0)
                medium["qaoa-simulated-p1"].update(means=dict(figures["means"]), ranges=dict(figures["ranges"]))
                self.refused_by_check(changed, says=("solver 'qaoa-simulated-p1'", says))
        # The unavailable solver above, without the figures, is accepted.
        changed = json.loads(EVIDENCE.read_bytes())
        next(s for s in changed["suites"] if s["suite"] == "assignment-medium")["solvers"][
            "qaoa-simulated-p1"].update(status="unavailable", refusedRuns=0)
        self.assertIs(bench.check_record(changed), changed)

    def test_every_ascii_punctuation_character_is_escaped_and_nothing_else(self):
        """Verification of d1cad33 (EV14-01, EV14-02): GitHub linked a URL, a 'www.' name or an e-mail
        address in a rule kind, and '$' and ':' were left for math and emoji. Each ASCII punctuation
        character but '-' is now escaped, and no letter, digit, space or character past ASCII is."""
        import string
        self.assertEqual(len(string.punctuation.replace("-", "")), 31)
        for character in string.punctuation.replace("-", ""):
            with self.subTest(character=character):
                self.assertEqual(bench._md(f"a{character}b"), f"a\\{character}b")
        for character in string.ascii_letters + string.digits + " -\u3164é–\u00a0":
            with self.subTest(character=character):
                self.assertEqual(bench._md(f"a{character}b"), f"a{character}b")
        record = json.loads(EVIDENCE.read_bytes())
        medium = record["suites"][1]["solvers"]
        medium["greedy"]["failedRunsBreaking"] = {"see https://example.com/x?a=1": 5, "www.example.com": 4}
        medium["simulated-annealing"]["failedRunsBreaking"] = {"a@b.co $x$ :smile: #87": 4}
        self.assertIs(bench.check_record(record), record)
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "r.json"
            path.write_text(json.dumps(record))
            report = self.fiqr("report", "--evidence", str(path))
        self.assertEqual(report.returncode, 0, report.stderr)
        self.assertIn("| see https\\:\\/\\/example\\.com\\/x\\?a\\=1 5, www\\.example\\.com 4 |", report.stdout)
        self.assertIn("| a\\@b\\.co \\$x\\$ \\:smile\\: \\#87 4 |", report.stdout)
        # A blank that is a letter, not a format character, is accepted, as the README says.
        record["suites"][0]["solvers"]["greedy"]["params"]["note"] = "a\u3164b"
        self.assertIs(bench.check_record(record), record)

    def test_a_solver_name_says_what_an_identifier_is(self):
        """Verification of d1cad33 (EV14-08): neither the README nor the message said what a short
        lowercase identifier is."""
        changed = json.loads(EVIDENCE.read_bytes())
        changed["suites"][0]["solvers"]["Greedy"] = changed["suites"][0]["solvers"].pop("greedy")
        self.refused_by_check(changed, says=("solver 'Greedy'", bench.IDENTIFIER))
        self.assertEqual(bench.IDENTIFIER, "a short lowercase identifier: 1 to 64 characters of a-z, 0-9, '+', "
                                           "'.', '_' and '-', the first a letter or digit")

    def test_the_versions_and_the_cross_check_are_checked(self):
        """Verification of d1cad33 (EV14-07): neither the optional packages' versions nor the Qiskit
        cross-check was checked, so `report` printed "agrees: yes" for a largest difference of 0.5, and
        qubits of -6."""
        refused = {
            "optional as a list": lambda r: r.update(optional=[]),
            "an empty version": lambda r: r["optional"].update(ortools=""),
            "a number as a version": lambda r: r["optional"].update(qiskit=2),
            "a boolean as a version": lambda r: r["optional"].update(ortools=True),
            "a cross-check as a list": lambda r: r.update(crossCheck=[]),
            "a cross-check as a string": lambda r: r.update(crossCheck="yes"),
            "an empty cross-check": lambda r: r.update(crossCheck={}),
            "no Qiskit version": lambda r: r["crossCheck"].pop("qiskit"),
            "an empty Qiskit version": lambda r: r["crossCheck"].update(qiskit=""),
            "a number as Qiskit's version": lambda r: r["crossCheck"].update(qiskit=2.6),
            "no qubits": lambda r: r["crossCheck"].pop("qubits"),
            "qubits of 0": lambda r: r["crossCheck"].update(qubits=0),
            "qubits of -6": lambda r: r["crossCheck"].update(qubits=-6),
            "qubits of true": lambda r: r["crossCheck"].update(qubits=True),
            "qubits of 6.0": lambda r: r["crossCheck"].update(qubits=6.0),
            "qubits as a string": lambda r: r["crossCheck"].update(qubits="6"),
            "qubits past the bound": lambda r: r["crossCheck"].update(qubits=bench.MAX_RUNS + 1),
            "a depth of 0": lambda r: r["crossCheck"].update(depthP=0),
            "a depth as a string": lambda r: r["crossCheck"].update(depthP="p"),
            "no difference": lambda r: r["crossCheck"].pop("maxProbabilityDifference"),
            "a negative difference": lambda r: r["crossCheck"].update(maxProbabilityDifference=-1e-12),
            "a boolean difference": lambda r: r["crossCheck"].update(maxProbabilityDifference=False),
            "a difference as a string": lambda r: r["crossCheck"].update(maxProbabilityDifference="0"),
            "no agreement": lambda r: r["crossCheck"].pop("agrees"),
            "an agreement as a string": lambda r: r["crossCheck"].update(agrees="yes"),
            "an agreement of 1": lambda r: r["crossCheck"].update(agrees=1),
            "agreeing at 0.5": lambda r: r["crossCheck"].update(maxProbabilityDifference=0.5, agrees=True),
            "agreeing at 1e-9": lambda r: r["crossCheck"].update(maxProbabilityDifference=1e-9, agrees=True),
            "disagreeing at 0": lambda r: r["crossCheck"].update(maxProbabilityDifference=0, agrees=False),
        }
        for name, change in refused.items():
            with self.subTest(case=name):
                record = json.loads(EVIDENCE.read_bytes())
                self.assertIsNotNone(record["crossCheck"])
                change(record)
                self.refused_by_check(record, says=("optional" if "version" in name and "Qiskit" not in name
                                                    or name == "optional as a list" else "crossCheck",))
        accepted = {
            "no cross-check": lambda r: r.update(crossCheck=None),
            "an absent cross-check": lambda r: r.pop("crossCheck"),
            "no optional package": lambda r: r.update(optional={"ortools": None, "qiskit": None}),
            "an unknown version": lambda r: r["optional"].update(ortools="unknown"),
            "one qubit at depth 1": lambda r: r["crossCheck"].update(qubits=1, depthP=1),
            "the bound": lambda r: r["crossCheck"].update(qubits=bench.MAX_RUNS, depthP=bench.MAX_RUNS),
            "an exact agreement": lambda r: r["crossCheck"].update(maxProbabilityDifference=0, agrees=True),
            "just below 1e-9": lambda r: r["crossCheck"].update(maxProbabilityDifference=9.99e-10, agrees=True),
            "disagreeing at 1e-9": lambda r: r["crossCheck"].update(maxProbabilityDifference=1e-9, agrees=False),
            "disagreeing at 0.5": lambda r: r["crossCheck"].update(maxProbabilityDifference=0.5, agrees=False),
        }
        for name, change in accepted.items():
            with self.subTest(case=name):
                record = json.loads(EVIDENCE.read_bytes())
                change(record)
                self.assertIs(bench.check_record(record), record)
        record = json.loads(EVIDENCE.read_bytes())
        record["crossCheck"].update(maxProbabilityDifference=0.5, agrees=False)
        self.assertIn("largest probability difference 5.0e-01, agrees: no.", bench.markdown(record))
        # Verification of d1cad33 (TS14-04): a record bench writes without the optional packages, as in CI.
        record = json.loads(EVIDENCE.read_bytes())
        record.update(optional={"ortools": None, "qiskit": None}, crossCheck=None)
        text = bench.markdown(record)
        self.assertIn("; OR-Tools absent, Qiskit absent. Times", text)
        self.assertNotIn("QAOA simulator against Qiskit", text)


if __name__ == "__main__":
    unittest.main()
