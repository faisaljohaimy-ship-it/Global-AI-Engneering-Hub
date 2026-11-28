"""review-f5 F5C-2: the browser ceiling is named as an owner decision where an operator acts on it.

The figures in BUILD_ENGINE.md and SECURITY_GOVERNOR.md are tied to the code: the governor's memory_mb ceiling is read
from its own refusal (sandbox_run validates the limit before it looks at the command, so nothing runs), and while
that ceiling is below build_engine.BROWSER_MEMORY_MB the documents must say that a default build() refuses the browser
suite and is never ok, and list OI-BROWSER under "What still needs the owner". When the owner raises the ceiling
these assertions fail on purpose: the documents must change with it.
"""
import pathlib
import re
import unittest

from engineering_os import build_engine, governor

DOCS = pathlib.Path(__file__).resolve().parents[1] / "docs" / "specs" / "gaie-20-layers"


def _section(text, heading):
    start = text.index(heading)
    following = re.search(r"^## ", text[start + len(heading):], re.MULTILINE)
    return text[start:start + len(heading) + following.start()] if following else text[start:]


def governor_memory_ceiling():
    """The governor's memory_mb upper bound, from its own invalid-limit refusal; nothing is run."""
    try:
        governor.sandbox_run(["/bin/true"], cwd="/nonexistent-f5-docs", timeout=1, memory_mb=1 << 40)
    except governor.GovernorDenied as denied:
        match = re.fullmatch(r"memory_mb: (\d+)\.\.(\d+)", denied.detail)
        if denied.reason == "invalid-limit" and match:
            return int(match.group(2))
        raise AssertionError(f"unexpected refusal: {denied}") from None
    raise AssertionError("the governor accepted memory_mb 2**40")


class BrowserOwnerDecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ceiling = governor_memory_ceiling()
        cls.build = (DOCS / "BUILD_ENGINE.md").read_text(encoding="utf-8")
        cls.governor_doc = (DOCS / "SECURITY_GOVERNOR.md").read_text(encoding="utf-8")

    def setUp(self):
        if self.ceiling >= build_engine.BROWSER_MEMORY_MB:
            self.fail(f"the governor's memory_mb ceiling is now {self.ceiling}: OI-BROWSER was decided, so update "
                      "BUILD_ENGINE.md section 6 step 3 and section 7 and SECURITY_GOVERNOR.md, then this test")

    def test_the_browser_request_is_refused_before_anything_runs(self):
        with self.assertRaises(governor.GovernorDenied) as caught:
            governor.sandbox_run(["/bin/true"], cwd="/nonexistent-f5-docs", timeout=1,
                                 memory_mb=build_engine.BROWSER_MEMORY_MB)
        self.assertEqual(caught.exception.reason, "invalid-limit")

    def test_section_7_lists_the_owner_decision_with_the_measured_figures(self):
        owner = _section(self.build, "## 7. What still needs the owner")
        item = owner[owner.index("**OI-BROWSER**"):]
        item = item[:item.index("\n- ")] if "\n- " in item else item
        self.assertIn("owner decision", item)
        for figure in (str(self.ceiling), str(build_engine.BROWSER_MEMORY_MB), "BROWSER_MEMORY_MB", "--process-only-e2e"):
            self.assertIn(figure, item)
        self.assertIn("never `ok`", item)

    def test_section_6_step_3_says_a_default_build_refuses_the_browser_suite(self):
        steps = _section(self.build, "## 6. How a project is created end to end")
        step = steps[steps.index("3. After the operator"):steps.index("\n4. ")]
        for words in ("OI-BROWSER", "refuses the browser suite", "`report[\"ok\"]` is", "false",
                      'e2e_isolation="process-only"', "--process-only-e2e"):
            self.assertIn(words, step)

    def test_the_governor_document_names_the_decision_where_the_ceiling_is_stated(self):
        row = next(line for line in self.governor_doc.splitlines() if line.startswith("| `build_engine.run_suites`"))
        self.assertIn(f"ceiling ({self.ceiling})", row)
        self.assertIn("owner decision OI-BROWSER", row)
        self.assertIn("never `ok`", row)
        limit = next(line for line in self.governor_doc.splitlines() if "is an address-space limit (RLIMIT_AS)" in line)
        self.assertIn(f"at most {self.ceiling}", limit)
        self.assertIn("(OI-BROWSER, BUILD_ENGINE.md §7)", self.governor_doc)


if __name__ == "__main__":
    unittest.main()
