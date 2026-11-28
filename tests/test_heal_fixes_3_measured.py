"""Follow-up fix recheck-heal-2 W1: a candidate that makes a measured finding much worse is introduced.

``healing.introduced`` compared instance counts per key only. In the reviewer's W1 case the
target already had a performance-regression on ``lib:score``; the only test-passing ``not``
removal took the 20 ms sleep path (median per call 0.0002 ms -> 20.15 ms) and was kept because
the key existed before, so its patch was offered. A measured key (``healing.MEASURED``:
performance-regression samples, memory-growth bytes) the reference already had is now
introduced when the candidate's best measurement exceeds ``MEASURED_TOLERANCE`` (2) times the
reference's worst one: CRITIQUE rejects and rolls the candidate back as ``new-finding``.

Synthetic detections are compared without running anything; the heal runs use synthetic
targets in temporary directories whose margins (a 20 ms sleep against a sub-microsecond call)
are many orders of magnitude wider than the tolerance.
"""

import json
import pathlib
import tempfile
import textwrap
import types
import unittest

from engineering_os import detectors, healing
from engineering_os.healing import MEASURED_TOLERANCE, heal, introduced

try:  # SEC-07: explicit process-only opt-in where the full sandbox tier is missing (tests/_target_code_mode.py)
    from tests._target_code_mode import opt_in_without_full_tier as setUpModule
except ImportError:  # imported from the tests directory (discover -s tests, layers.verify)
    from _target_code_mode import opt_in_without_full_tier as setUpModule

TESTS = {"start": "tests", "pattern": "test_*.py"}
NOW = 1_800_000_000
POLICY = {"max_iterations": 2, "test_timeout_s": 60}
PERF = {"schema_version": 1, "functions": {"lib:score": {"median_ms": 1e-06, "tolerance": 1, "args": ["abc"], "repeats": 3, "number": 3}}}
MANIFEST = {"schema_version": 1, "name": "v3", "performance": {"baseline": "perf.json"}}
SCORE_TEST = "import unittest\nimport lib\n\n\nclass T(unittest.TestCase):\n    def test_score(self):\n        self.assertEqual(lib.score('abc'), 3)\n"
# The reviewer's W1 target, verbatim: the only 'not' removal that passes the test takes the sleep path.
W1_LIB = "\nimport time\n\n\ndef score(word, fast=True):\n    if not fast:\n        time.sleep(0.02)\n        return len(word)\n    return len(word) + 1\n"
# Control: the same shape, but the test-passing 'not' removal leaves the sleep path (it gets faster).
FASTER_LIB = "\nimport time\n\n\ndef score(word, fast=False):\n    if not fast:\n        time.sleep(0.02)\n        return len(word) + 1\n    return len(word)\n"


def perf(key, samples, severity="medium"):
    evidence = {"median_ms": sorted(samples)[len(samples) // 2] if isinstance(samples, list) and samples else None,
                "baseline_ms": 1e-06, "ratio": 1.0, "tolerance": 1, "samples_ms": samples}
    return {"id": f"performance-regression-{key}-{samples}", "key": key, "detector": "performance", "kind": "performance-regression",
            "severity": severity, "location": {"path": "lib.py", "line": None, "symbol": "lib:score"}, "evidence": evidence}


def memory(key, growth):
    return {"id": f"memory-growth-{key}-{growth}", "key": key, "detector": "memory", "kind": "memory-growth", "severity": "high",
            "location": {"path": "leaky.py", "line": 3, "symbol": "leaky:leak"},
            "evidence": {"growth_bytes": growth, "round_deltas": [1, 1], "calls_per_round": 10, "threshold_bytes": 1000, "top_sites": []}}


def detection(*rows):
    return {"findings": list(rows), "detectors": []}


class MeasuredIntroducedTests(unittest.TestCase):
    def test_the_reviewers_w1_measurements_are_a_worse_finding_under_the_same_key(self):
        before = detection(perf("k", [0.00019, 0.0002, 0.00021]))
        after = detection(perf("k", [20.12, 20.15, 20.2]))
        [row] = introduced(before, after)["new_findings"]
        self.assertEqual((row["kind"], row["severity"], row["symbol"], row["instances"], row["previously"]),
                         ("performance-regression", "medium", "lib:score", 1, 1))
        self.assertEqual(row["worsened"], {"measure": "samples_ms", "tolerance": MEASURED_TOLERANCE})
        self.assertNotIn("evidence", row)
        self.assertNotIn("20.1", json.dumps(row))  # deterministic: no measured value is copied

    def test_a_measurement_within_the_tolerance_or_better_is_not_introduced(self):
        before = detection(perf("k", [0.0002, 0.0003, 0.0004]))
        for samples in ([0.0008, 0.0009, 0.001], [0.0004, 0.0005, 0.0006], [0.0001, 0.0001, 0.0002], [0.0002, 0.0003, 0.0004]):
            with self.subTest(samples=samples):
                self.assertEqual(introduced(before, detection(perf("k", samples)))["new_findings"], [])

    def test_the_boundary_is_strictly_more_than_the_tolerance_times_the_worst_reference_sample(self):
        before = detection(perf("k", [1.0, 4.0]))
        self.assertEqual(introduced(before, detection(perf("k", [8.0, 30.0])))["new_findings"], [])
        self.assertEqual(len(introduced(before, detection(perf("k", [8.0001, 30.0])))["new_findings"]), 1)

    def test_overlapping_noisy_ranges_never_count_as_worse(self):
        before = detection(perf("k", [0.0002, 0.0002, 0.0009]))
        self.assertEqual(introduced(before, detection(perf("k", [0.0005, 0.0006, 0.0007])))["new_findings"], [])

    def test_memory_growth_is_measured_too(self):
        before = detection(memory("m", 70_000))
        [row] = introduced(before, detection(memory("m", 150_000)))["new_findings"]
        self.assertEqual((row["kind"], row["severity"], row["worsened"]), ("memory-growth", "high", {"measure": "growth_bytes", "tolerance": 2.0}))
        for growth in (140_000, 70_000, 1_000):
            with self.subTest(growth=growth):
                self.assertEqual(introduced(before, detection(memory("m", growth)))["new_findings"], [])

    def test_an_unreadable_measurement_counts_as_worse(self):
        good = perf("k", [0.0002, 0.0003])
        for samples in (None, [], [float("nan")], [True], [-1.0], ["1"], [0.0002, float("inf")]):
            with self.subTest(samples=samples):
                self.assertEqual(len(introduced(detection(good), detection(perf("k", samples)))["new_findings"]), 1)
                self.assertEqual(len(introduced(detection(perf("k", samples)), detection(good))["new_findings"]), 1)
        no_evidence = dict(good, evidence=None)
        self.assertEqual(len(introduced(detection(good), detection(no_evidence))["new_findings"]), 1)

    def test_numeric_evidence_of_an_unmeasured_kind_is_never_compared(self):
        def api(status):
            return {"id": f"api-error-status-{status}", "key": "a", "detector": "broken-apis", "kind": "api-error-status", "severity": "high",
                    "location": {"path": "app.py", "line": None, "symbol": "GET /x"}, "evidence": {"route": "/x", "status": status, "expected_status": 200}}
        self.assertEqual(introduced(detection(api(400)), detection(api(503)))["new_findings"], [])
        self.assertEqual(set(healing.MEASURED), {"performance-regression", "memory-growth"})

    def test_the_severity_threshold_still_applies_and_an_added_instance_reports_both(self):
        before = detection(perf("k", [0.001], severity="low"))
        after = detection(perf("k", [5.0], severity="low"))
        self.assertEqual(introduced(before, after)["new_findings"], [])
        [row] = introduced(before, after, minimum="info")["new_findings"]
        self.assertIn("worsened", row)
        [row] = introduced(detection(perf("k", [0.001])), detection(perf("k", [0.001]), perf("k", [9.0])))["new_findings"]
        self.assertEqual((row["instances"], row["previously"], "worsened" in row), (2, 1, True))
        [row] = introduced(detection(perf("k", [0.001])), detection(perf("k", [0.001]), perf("k", [0.0015])))["new_findings"]
        self.assertEqual((row["instances"], row["previously"], "worsened" in row), (2, 1, False))


class MeasuredLedgerTests(unittest.TestCase):
    def test_a_worsened_key_gives_one_introduced_row_with_its_own_reason(self):
        initial = detection(perf("k", [0.0002]))
        final = detection(perf("k", [20.0]))
        entries = introduced(initial, final, minimum="info")["new_findings"]
        self.assertEqual(healing._introduced_rows(initial, final, entries), final["findings"])
        self.assertEqual(healing._introduced_rows(initial, initial, introduced(initial, initial, minimum="info")["new_findings"]), [])
        run = types.SimpleNamespace(iterations=[], accepted=[], baseline={"tests": {}}, initial=initial,
                                    defects=lambda rows: [row for row in rows if healing.RANK[row["severity"]] >= healing.RANK["medium"]],
                                    failing=lambda outcomes: [])
        rows = healing._ledger(run, final, {})
        self.assertEqual([(row["kind"], row["status"]) for row in rows],
                         [("performance-regression", "unrepaired"), ("performance-regression", "introduced")])
        self.assertIn("its measurement in the final detection of the repaired copy is worse than 2 times", rows[1]["reason"])
        self.assertNotIn("absent at the start", rows[1]["reason"])


class MeasuredDocumentationTests(unittest.TestCase):
    def test_section_3_documents_the_measured_rule_and_its_tolerance(self):
        text = (pathlib.Path(__file__).resolve().parents[1] / "docs" / "specs" / "gaie-20-layers" / "SELF_HEALING.md").read_text(encoding="utf-8")
        loop = text[text.index("## 3. The governed loop"):text.index("## 4. Guarantees")]
        for word in ("`healing.MEASURED`", "`samples_ms`", "`growth_bytes`", "`MEASURED_TOLERANCE` (2)", "`worsened`",
                     "unreadable measurement counts"):
            self.assertIn(word, loop)
        self.assertEqual(MEASURED_TOLERANCE, 2.0)


class DetectorFieldTests(unittest.TestCase):
    """MEASURED names the fields the real detectors write (both run target code in the sandbox)."""

    def test_the_performance_and_memory_detectors_write_the_measured_fields(self):
        with tempfile.TemporaryDirectory(prefix="gaie-hf3m-") as scratch:
            root = pathlib.Path(scratch) / "t"
            root.mkdir()
            (root / "lib.py").write_text(W1_LIB, encoding="utf-8")
            (root / "leaky.py").write_text("STORE = []\n\n\ndef leak():\n    STORE.append(bytearray(4096))\n", encoding="utf-8")
            (root / "perf.json").write_text(json.dumps(PERF), encoding="utf-8")
            box = detectors.Sandbox(pathlib.Path(scratch) / "box", timeout=60)
            timing = detectors.detect_performance(root, MANIFEST, sandbox=box)
            leak = detectors.detect_memory(root, {"memory": [{"module": "leaky", "function": "leak", "calls": 50, "threshold_bytes": 1000}]}, sandbox=box)
        for report in (timing, leak):
            self.assertEqual(report["status"], "ran", report)
            [row] = report["findings"]
            self.assertIn(row["kind"], healing.MEASURED)
            self.assertIsNotNone(healing._measurement(row), row["evidence"])
            self.assertEqual(introduced(detection(row), detection(row))["new_findings"], [])


def run_heal(lib, scratch):
    target = pathlib.Path(scratch) / "t"
    (target / "tests").mkdir(parents=True)
    (target / "lib.py").write_text(lib, encoding="utf-8")
    (target / "tests" / "test_lib.py").write_text(SCORE_TEST, encoding="utf-8")
    (target / "perf.json").write_text(json.dumps(PERF), encoding="utf-8")
    (target / "healing.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    return heal(target, workdir=pathlib.Path(scratch) / "w", tests=TESTS, now=NOW, policy=POLICY)


class WorsenedHealTests(unittest.TestCase):
    """The reviewer's PoC: the slow 'not' removal is rejected and rolled back, never offered."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory(prefix="gaie-hf3w-") as scratch:
            cls.result = run_heal(W1_LIB, scratch)

    def test_the_slow_candidate_is_rolled_back_as_a_new_finding(self):
        [trial] = [row for row in self.result["trials"] if "'not fast' -> 'fast'" in row["candidate"]]
        self.assertEqual(trial["repair"], "rolled-back")
        self.assertTrue(trial["rollback_verified"])
        self.assertEqual(trial["critique"]["reasons"], ["new-finding"])
        [row] = trial["critique"]["recheck"]["new_findings"]
        self.assertEqual((row["kind"], row["symbol"], row["instances"], row["previously"], row["worsened"]["measure"]),
                         ("performance-regression", "lib:score", 1, 1, "samples_ms"))

    def test_the_offered_patch_keeps_the_fast_path(self):
        result = self.result
        self.assertFalse(any("'not fast' -> 'fast'" in row["description"] for row in result["repairs"]))
        self.assertTrue(result["validation"]["passed"], result["validation"]["checks"])
        self.assertEqual(result["validation"]["new_findings"], [])
        self.assertNotIn("+    if fast:", result["patch"] or "")
        self.assertIn("+    return len(word) + 0", result["patch"])
        self.assertEqual(result["status"], "partially-repaired")  # the pre-existing regression stays unrepaired
        self.assertEqual([(row["kind"], row["status"]) for row in result["defects"] if row["type"] == "finding"],
                         [("performance-regression", "unrepaired")])


class FasterHealTests(unittest.TestCase):
    """Control: the same key with a measurement that improves is kept, as before."""

    def test_a_candidate_that_makes_the_measured_finding_faster_is_kept(self):
        with tempfile.TemporaryDirectory(prefix="gaie-hf3f-") as scratch:
            result = run_heal(FASTER_LIB, scratch)
        [kept] = [row for row in result["trials"] if row["repair"] == "kept"]
        self.assertIn("'not fast' -> 'fast'", kept["candidate"])
        self.assertEqual(kept["critique"]["recheck"], {"new_findings": [], "not_rechecked": []})
        self.assertTrue(result["validation"]["passed"], result["validation"]["checks"])
        self.assertEqual(result["validation"]["introduced_findings"], [])
        self.assertIn("+    if fast:", result["patch"])
        self.assertEqual(result["status"], "partially-repaired")
        self.assertNotIn("introduced", {row["status"] for row in result["defects"]})


if __name__ == "__main__":
    unittest.main()
