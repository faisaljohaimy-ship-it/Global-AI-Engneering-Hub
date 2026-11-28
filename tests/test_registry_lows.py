"""registry-lows lane: the release review gate is built from L20 assurance receipts (AUTHZ-2), a
self-approving or path-owning reviewer is refused, receipts say `authenticated: false`, the build
route holds `read:repo`, and LAYERS.md does not count a working-tree run as a layer receipt.

Every release case runs on the synthetic Scenario G repository and a private assurance state
directory in a temporary directory; nothing in this checkout or in ~/.gaie is written. The role
registry is the real governance/agent-roles.json.
"""
import contextlib
import importlib.util
import io
import json
import pathlib
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import assurance, gaie_router as router, release_engine as engine  # noqa: E402


def _fixture():
    spec = importlib.util.spec_from_file_location("scenario_g_registry_lows", ROOT / "tests/fixtures/release/scenario_g.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


F = _fixture()
PRODUCER = "github-integration-release-engineer"
REVIEWER = "independent-assurance-engineer"
BOUND = ["VERSION", "pkg/package.json"]


def findings(key="release-1-1-0", verdict="approve", rows=()):
    return {"key": key, "target": "synthetic release 1.1.0", "verdict": verdict, "findings": list(rows)}


class ReleaseGateFromReceipts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = pathlib.Path(tempfile.mkdtemp(prefix="gaie-rl-"))
        cls.addClassCleanup(shutil.rmtree, cls.scratch, ignore_errors=True)
        cls.template = F.build(cls.scratch / "template")
        cls.count = 0

    def setUp(self):
        type(self).count += 1
        self.f = F.copy_fixture(self.template, self.scratch / f"x{self.count}")
        self.repo, self.tested = self.f["repo"], self.f["tested"]
        self.state = self.scratch / f"state{self.count}"

    def record(self, document=None, *, producer=PRODUCER, reviewer=REVIEWER, paths=BOUND, commit=None):
        return assurance.record(document or findings(), producer=producer, reviewer=reviewer, paths=list(paths),
                                commit=commit or self.tested, root=self.repo, state_dir=self.state,
                                at="2026-01-02T11:00:00Z")

    def build(self, keys=("release-1-1-0",), **kw):
        return engine.review_gate_from_assurance(list(keys), commit=kw.pop("commit", self.tested),
                                                 producer=kw.pop("producer", PRODUCER), root=self.repo,
                                                 state_dir=self.state, **kw)

    def evidence(self, **assurance_fields):
        return {"receipts": F.receipts(self.tested), "authorization": F.authorization(self.tested),
                "repository": F.REPOSITORY,
                "assurance": {"keys": ["release-1-1-0"], "producer": PRODUCER, "state_dir": str(self.state),
                              **assurance_fields}}

    def test_gate_from_a_verified_independent_receipt_passes_and_says_unauthenticated(self):
        self.record()
        result = self.build(paths=BOUND)
        self.assertEqual(result["schema"], engine.REVIEW_GATE_SCHEMA)
        self.assertEqual((result["passed"], result["failed"], result["reviewers"]), (True, [], [REVIEWER]))
        self.assertIs(result["authenticated"], False)
        self.assertIn("authenticated: false", result["limits"])
        self.assertEqual((result["commit"], result["producer"], result["source"]),
                         (self.tested, PRODUCER, "assurance-receipts"))
        refusals, facts = engine.check_review_gate(result, self.tested)
        self.assertEqual(refusals, [])
        self.assertEqual(facts["sha256"], engine.digest(result))

    def test_stale_other_commit_other_producer_or_unbound_path_fails_the_release_gate(self):
        self.record()
        cases = {"other commit": dict(commit="b" * 40), "other producer": dict(producer="master-build-engine-engineer"),
                 "unbound path": dict(paths=["README.md"]), "missing receipt": dict(keys=["nothing-here"])}
        for name, change in cases.items():
            with self.subTest(name):
                result = self.build(**change)
                self.assertFalse(result["passed"])
                self.assertTrue(result["failed"])
                self.assertEqual(engine.check_review_gate(result, change.get("commit", self.tested))[0][0]["code"],
                                 "review-gate-failed")
        (self.repo / "VERSION").write_text("9.9.9\n", encoding="utf-8")
        stale = self.build()
        self.assertFalse(stale["passed"])
        self.assertIn("stale receipt", "; ".join(stale["items"][0]["reasons"]))

    def test_a_self_approving_reviewer_is_refused_even_when_the_assurance_gate_approves(self):
        """The release layer checks independence itself; it does not rely on assurance.gate alone."""
        self.record()
        approved = assurance.gate(["release-1-1-0"], root=self.repo, state_dir=self.state)
        row = dict(approved["items"][0], reviewer=PRODUCER)
        with mock.patch.object(assurance, "gate", return_value={**approved, "items": [row]}):
            result = self.build()
        self.assertFalse(result["passed"])
        self.assertIn("self-approval refused", "; ".join(result["items"][0]["reasons"]))
        codes = {item["code"] for item in engine.check_review_gate(result, self.tested)[0]}
        self.assertLessEqual({"review-gate-failed", "review-gate-self-review"}, codes)

    def test_a_reviewer_that_owns_a_path_under_review_is_refused(self):
        self.record()
        approved = assurance.gate(["release-1-1-0"], root=self.repo, state_dir=self.state)
        receipt, _ = assurance.load_receipt("release-1-1-0", state_dir=self.state)
        owned = dict(receipt, files={**receipt["files"], "engineering_os/assurance.py": "0" * 64})
        with mock.patch.object(assurance, "gate", return_value=approved), \
                mock.patch.object(assurance, "load_receipt", return_value=(owned, None)):
            result = self.build()
        self.assertFalse(result["passed"])
        self.assertIn(f"reviewer {REVIEWER} owns 1 path(s) under review", "; ".join(result["items"][0]["reasons"]))
        # and through --assurance-paths, with the real gate: the path is also unbound, so it fails closed twice over
        self.assertFalse(self.build(paths=["engineering_os/assurance.py"])["passed"])

    def test_record_refuses_self_review_and_owners_before_any_release_gate_exists(self):
        with self.assertRaises(assurance.IndependenceError):
            self.record(reviewer=PRODUCER)
        with self.assertRaises(assurance.IndependenceError):
            self.record(producer=REVIEWER, reviewer=PRODUCER, paths=[".github/workflows/ci.yml"])

    def test_plan_and_record_build_the_gate_from_receipts_and_verify_record_rebuilds_it(self):
        self.record()
        plan = engine.plan(self.repo, F.PROFILE, F.VERSION, self.tested, now=F.NOW, **self.evidence())
        self.assertEqual(plan["decision"], "ELIGIBLE", plan["refusals"])
        gate = self.build()
        self.assertEqual(plan["record"]["review_gate"]["sha256"], engine.digest(gate))
        out = self.scratch / f"records{self.count}" / "release.json"
        written = engine.record(self.repo, F.PROFILE, F.VERSION, self.tested, out=out, now=F.NOW, **self.evidence())
        self.assertTrue(written["written"])
        verified = engine.verify_record(self.repo, F.PROFILE, out, assurance=self.evidence()["assurance"])
        self.assertEqual(verified["status"], "VERIFIED", verified["reasons"])
        self.record(findings(verdict="block"))
        changed = engine.verify_record(self.repo, F.PROFILE, out, assurance=self.evidence()["assurance"])
        self.assertIn("review-gate-changed", {row["code"] for row in changed["reasons"]})

    def test_plan_refuses_a_blocked_receipt_both_gate_inputs_and_bad_assurance_evidence(self):
        self.record(findings(verdict="block"))
        blocked = engine.plan(self.repo, F.PROFILE, F.VERSION, self.tested, now=F.NOW, **self.evidence())
        self.assertEqual([row["code"] for row in blocked["refusals"]], ["review-gate-failed"])
        both = engine.plan(self.repo, F.PROFILE, F.VERSION, self.tested, now=F.NOW,
                           review_gate=F.gate(self.tested), **self.evidence())
        self.assertIn("review-gate-ambiguous", {row["code"] for row in both["refusals"]})
        for bad in ({"keys": ["release-1-1-0"]}, {"keys": [], "producer": PRODUCER},
                    {"keys": ["release-1-1-0"], "producer": PRODUCER, "extra": 1}):
            evidence = dict(self.evidence(), assurance=bad)
            with self.subTest(bad=bad):
                refused = engine.plan(self.repo, F.PROFILE, F.VERSION, self.tested, now=F.NOW, **evidence)
                self.assertEqual([row["code"] for row in refused["refusals"]], ["review-gate-assurance-invalid"])

    def test_cli_review_gate_prints_the_unauthenticated_gate_and_exits_by_its_result(self):
        self.record()
        argv = ["review-gate", "--root", str(self.repo), "--commit", self.tested, "--assurance-keys", "release-1-1-0",
                "--producer", PRODUCER, "--assurance-state", str(self.state)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(engine.main(argv), 0)
        result = json.loads(out.getvalue())
        self.assertEqual((result["passed"], result["authenticated"]), (True, False))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(engine.main([*argv[:-4], "--producer", REVIEWER, *argv[-2:]]), 1)


class HandWrittenGate(unittest.TestCase):
    C = "a" * 40

    def test_a_reviewers_list_naming_the_producer_is_self_review(self):
        gate = {"commit": self.C, "passed": True, "producer": PRODUCER, "reviewers": [REVIEWER, PRODUCER]}
        self.assertEqual([row["code"] for row in engine.check_review_gate(gate, self.C)[0]], ["review-gate-self-review"])
        gate["reviewers"] = "not-a-list"
        self.assertIn("review-gate-invalid", {row["code"] for row in engine.check_review_gate(gate, self.C)[0]})

    def test_a_gate_that_claims_authentication_is_refused(self):
        for claim in (True, "yes", None):
            with self.subTest(claim=claim):
                gate = {"commit": self.C, "passed": True, "authenticated": claim}
                self.assertEqual([row["code"] for row in engine.check_review_gate(gate, self.C)[0]],
                                 ["review-gate-authenticated-claim"])
        self.assertEqual(engine.check_review_gate({"commit": self.C, "passed": True, "authenticated": False}, self.C)[0], [])


class AssuranceOutputSaysUnauthenticated(unittest.TestCase):
    def test_verify_rows_and_cli_text_state_authenticated_false(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="gaie-rl-a-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "tree/pkg").mkdir(parents=True)
        (tmp / "tree/pkg/a.py").write_text("x = 1\n", encoding="utf-8")
        (tmp / "f.json").write_text(json.dumps(findings("lane-a")), encoding="utf-8")
        common = ["--root", str(tmp / "tree"), "--state", str(tmp / "state")]
        texts = {}
        for name, argv in (("record", ["record", "--review", str(tmp / "f.json"), "--producer", PRODUCER,
                                       "--reviewer", REVIEWER, "--paths", "pkg/a.py"]),
                           ("verify", ["verify", "lane-a"]), ("gate", ["gate", "lane-a"]), ("status", ["status"])):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(assurance.main([*argv, *common]), 0, name)
            texts[name] = out.getvalue()
        for name, text in texts.items():
            with self.subTest(name):
                self.assertIn("advisory, authenticated: false", text)
        row = assurance.verify("lane-a", root=tmp / "tree", state_dir=tmp / "state")
        self.assertIs(row["authenticated"], False)


class BuildRouteReadsTheRepository(unittest.TestCase):
    def test_every_intent_holds_the_registry_permissions_of_its_base_grant_actions(self):
        registry = {row["id"]: row for row in json.loads((ROOT / "governance/engines.json").read_text(encoding="utf-8"))}
        intents = router.policy()["control_plane"]["intents"]
        self.assertEqual(router.policy()["policy_version"], "1.4.0")
        self.assertIn("read:repo", intents["build"]["permissions"])
        for intent, spec in intents.items():
            needed = {permission for engine_id, actions in spec["engines"].items() for action in actions
                      if action in registry.get(engine_id, {}).get("actions", {})
                      for permission in registry[engine_id]["actions"][action]["permissions"]}
            with self.subTest(intent=intent):
                self.assertLessEqual(needed, set(spec["permissions"]))

    def test_router_grant_table_lists_each_intents_policy_permissions(self):
        text = (ROOT / "docs/specs/gaie-20-layers/ROUTER.md").read_text(encoding="utf-8")
        body = text[text.index("| Intent | Engines and actions in the base grant | Permissions |"):]
        body = body[:body.index("\n\n")]
        intents = router.policy()["control_plane"]["intents"]
        seen = set()
        for line in body.splitlines()[2:]:
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            for intent in (name.strip() for name in cells[0].split(",")):
                seen.add(intent)
                with self.subTest(intent=intent):
                    self.assertEqual(re.findall(r"`([a-z]+:[a-z-]+)`", cells[2]), intents[intent]["permissions"])
        self.assertEqual(seen, set(intents))


class LayerEvidenceWording(unittest.TestCase):
    def test_a_working_tree_run_is_not_reported_as_a_verified_layer(self):
        text = (ROOT / "docs/specs/gaie-20-layers/LAYERS.md").read_text(encoding="utf-8")
        status = " ".join(text[text.index("## Evidence status"):].split())
        self.assertNotIn("re-recorded in the working tree only, L06 was VERIFIED", status)
        self.assertIn("binds no commit and is not a receipt: both rows below stay FAILED", status)
        for layer in ("L06", "L16"):
            self.assertRegex(status, rf"\| {layer} \| FAILED \|")


if __name__ == "__main__":
    unittest.main()
