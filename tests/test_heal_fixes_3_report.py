"""Follow-up fix recheck-heal-2 NEW-1: the isolation text follows the runs per tier, refused ones included.

When one sandbox run was refused (``GovernorDenied``) and the others ran in the governor's
full tier, the heal report (and the upgrade report, which reuses the helpers) said
``network_guard: target-code-not-run`` and "target code was not run", although target code
had run five times. ``_network_guard`` and ``_isolation_limit`` now derive their text from the
runs that executed (``governor-full``, ``process-only``) and name the refused ones; a refused
run still keeps ``os_sandbox_claimed`` false (``Sandbox.summary()`` is unchanged).

The helper cases are synthetic summaries; the heal run injects one refusal on a host with the
full tier and is skipped elsewhere.
"""

import pathlib
import tempfile
import types
import unittest
from unittest import mock

from engineering_os import governor, healing, upgrade_engine
from engineering_os.healing import heal

try:  # SEC-07: explicit process-only opt-in where the full sandbox tier is missing (tests/_target_code_mode.py)
    from tests._target_code_mode import opt_in_without_full_tier as setUpModule
except ImportError:  # imported from the tests directory (discover -s tests, layers.verify)
    from _target_code_mode import opt_in_without_full_tier as setUpModule

OS_GUARD = "os-network-namespace-private-loopback+python-socket-guard"
NOT_RUN = "target code was not run"


def summary(tiers, mode="os"):
    return {"mode": mode, "tiers": dict(sorted(tiers.items())), "audit_log": None,
            "os_sandbox": mode == "os" and set(tiers) <= {"governor-full"} and bool(tiers)}


class IsolationTextTests(unittest.TestCase):
    def text(self, tiers, mode="os"):
        sandbox = summary(tiers, mode)
        return healing._network_guard(sandbox), healing._isolation_limit(sandbox)

    def test_full_runs_with_a_refused_one_say_what_ran_and_what_was_refused(self):
        guard, limit = self.text({"governor-full": 5, "refused": 1})
        self.assertEqual(guard, OS_GUARD)
        self.assertIn("ran only in the governor's full OS sandbox (runs per tier: governor-full x5, refused x1)", limit)
        self.assertIn("The sandbox refused 1 run, which executed nothing.", limit)
        self.assertNotIn(NOT_RUN, limit)
        self.assertFalse(summary({"governor-full": 5, "refused": 1})["os_sandbox"])  # the claim stays conservative
        self.assertIn("The sandbox refused 2 runs,", self.text({"governor-full": 2, "refused": 2})[1])

    def test_the_single_tier_cases_keep_their_wording(self):
        guard, limit = self.text({"governor-full": 11})
        self.assertEqual(guard, OS_GUARD)
        self.assertTrue(limit.startswith("Target code ran only in the governor's full OS sandbox (runs per tier: governor-full x11); "))
        self.assertNotIn("refused", limit)
        guard, limit = self.text({"process-only": 9}, mode="process-only")
        self.assertEqual(guard, "python-socket-loopback-only")
        self.assertIn("audited process-only mode (runs per tier: process-only x9)", limit)
        self.assertIn("no OS isolation", limit)
        guard, limit = self.text({"refused": 5})
        self.assertEqual(guard, "target-code-not-run")
        self.assertIn(f"so {NOT_RUN} (runs per tier: refused x5)", limit)

    def test_nothing_recorded_is_not_called_a_refusal(self):
        guard, limit = self.text({})
        self.assertEqual(guard, "target-code-not-run")
        self.assertEqual(limit, "No target code ran (no sandbox run was recorded).")

    def test_any_run_outside_the_full_tier_gives_the_weakest_guard(self):
        guard, limit = self.text({"process-only": 2, "refused": 2}, mode="process-only")
        self.assertEqual(guard, "python-socket-loopback-only")
        self.assertIn("process-only mode", limit)
        self.assertIn("The sandbox refused 2 runs, which executed nothing.", limit)
        guard, limit = self.text({"governor-full": 1, "process-only": 2})
        self.assertEqual(guard, "python-socket-loopback-only")
        self.assertIn("full OS sandbox in 1 run and outside it in 2 runs", limit)
        self.assertIn("no OS isolation", limit)
        self.assertEqual(self.text({"governor-full": 0, "refused": 1})[0], "target-code-not-run")

    def test_the_upgrade_report_uses_the_same_derivation(self):
        run = types.SimpleNamespace(sandbox=types.SimpleNamespace(summary=lambda: summary({"governor-full": 4, "refused": 1})))
        sandbox, guarantees, limits = upgrade_engine._isolation(run)
        self.assertEqual((sandbox["tiers"], guarantees["os_sandbox_claimed"], guarantees["network_guard"]),
                         ({"governor-full": 4, "refused": 1}, False, OS_GUARD))
        self.assertIn("The sandbox refused 1 run, which executed nothing.", limits)
        self.assertNotIn(NOT_RUN, limits)
        sandbox, guarantees, limits = upgrade_engine._isolation(types.SimpleNamespace(sandbox=None))
        self.assertEqual(guarantees["network_guard"], "target-code-not-run")
        self.assertIn("No target code ran in this run", limits)

    def test_section_5_documents_the_refused_count(self):
        text = (pathlib.Path(__file__).resolve().parents[1] / "docs" / "specs" / "gaie-20-layers" / "SELF_HEALING.md").read_text(encoding="utf-8")
        limits = text[text.index("## 5. Limitations"):]
        self.assertIn("which executed nothing", limits)
        self.assertIn("runs that executed", limits)


class UpgradeSandboxDocumentationTests(unittest.TestCase):
    """recheck-heal-2 NEW-2: section 5 said the upgrade report lacked the sandbox summary; d71b398 added it."""

    def test_section_5_says_the_upgrade_reports_carry_the_summary(self):
        text = (pathlib.Path(__file__).resolve().parents[1] / "docs" / "specs" / "gaie-20-layers" / "SELF_HEALING.md").read_text(encoding="utf-8")
        self.assertNotIn("does not carry the summary yet", text)
        self.assertIn("upgrade engine's reports (`upgrade_engine.upgrade`, audit mode included) carry the same\n  `sandbox` summary", text)
        source = pathlib.Path(upgrade_engine.__file__).read_text(encoding="utf-8")
        self.assertEqual(source.count("sandbox, guarantees, limits = _isolation(run)"), 2)  # audit and upgrade reports
        self.assertIn("healing._network_guard(sandbox)", source)
        self.assertIn("healing._isolation_limit(sandbox)", source)


class MixedTierHealTests(unittest.TestCase):
    """The reviewer's mixed_tier.py: one governor.sandbox_run call refused, the others in the full tier."""

    def test_a_mixed_run_reports_that_target_code_ran_in_the_full_tier(self):
        if governor.isolation_probe()["tier"] != "full":
            self.skipTest("needs the governor's full sandbox tier to mix full and refused runs")
        real, calls = governor.sandbox_run, [0]

        def flaky(*args, **kwargs):
            calls[0] += 1
            if calls[0] == 3:
                raise governor.GovernorDenied("transient: could not create namespaces")
            return real(*args, **kwargs)

        with tempfile.TemporaryDirectory(prefix="gaie-hf3r-") as scratch:
            target = pathlib.Path(scratch) / "t"
            (target / "tests").mkdir(parents=True)
            (target / "lib.py").write_text("def double(n):\n    return n * 3\n", encoding="utf-8")
            (target / "tests" / "test_lib.py").write_text(
                "import unittest\nimport lib\n\n\nclass T(unittest.TestCase):\n    def test_double(self):\n        self.assertEqual(lib.double(4), 8)\n",
                encoding="utf-8")
            with mock.patch.object(governor, "sandbox_run", flaky):
                result = heal(target, workdir=pathlib.Path(scratch) / "w", tests={"start": "tests", "pattern": "test_*.py"},
                              policy={"max_iterations": 1, "test_timeout_s": 60}, now=1_800_000_000)
        tiers = result["sandbox"]["tiers"]
        self.assertEqual(tiers["refused"], 1)
        self.assertGreater(tiers["governor-full"], 1)
        self.assertEqual(set(tiers), {"governor-full", "refused"})
        self.assertFalse(result["guarantees"]["os_sandbox_claimed"])
        self.assertEqual(result["guarantees"]["network_guard"], OS_GUARD)
        self.assertIn("ran only in the governor's full OS sandbox", result["limits"])
        self.assertIn("The sandbox refused 1 run, which executed nothing.", result["limits"])
        self.assertNotIn(NOT_RUN, result["limits"])


if __name__ == "__main__":
    unittest.main()
