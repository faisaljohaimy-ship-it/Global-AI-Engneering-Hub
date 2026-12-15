import copy
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock


TOOL = Path(__file__).resolve().parents[1] / "soak.py"
if not TOOL.exists():
    TOOL = Path(__file__).resolve().parents[1] / "tools" / "soak.py"
spec = importlib.util.spec_from_file_location("soak", TOOL)
soak = importlib.util.module_from_spec(spec)
spec.loader.exec_module(soak)


class SoakTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="f1-soak-test-")
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        os.chmod(self.folder, 0o700)
        self.clock = {"wall": 1000.0, "monotonic": 100.0, "boot_id": "boot-a"}
        with mock.patch.object(soak, "clock_point", return_value=self.clock):
            self.run = soak.initialize(self.folder, Path("/source"), Path("/state"), "local-smoke", 48, 60, 5, 2)

    def row(self, elapsed=5, states=None):
        return {"sequence": 0, "clock": self.clock, "elapsed_seconds": elapsed, "clock_flags": [],
                "probe_id": soak.probe_id(self.run, 0), "errors": [],
                "probe_counts": states or {"queued": 0, "leased": 0, "done": 1, "dead": 0},
                "status": {"supervisor": {"running": True}}}

    def test_host_cannot_shorten_or_override_duration(self):
        for args in [("host", 1, 60, None, 120), ("host", 48, 60, 1, 120),
                     ("host", float("nan"), 60, None, 120), ("host", 48, 301, None, 120)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                soak.validate_config(*args)
        self.assertEqual(soak.validate_config("host", 48, 60, None, 120), 172800)

    def test_local_fast_mode_never_claims_host_or_48h(self):
        report = soak.make_report(self.run, [self.row(200000)])
        self.assertEqual(report["sampler_status"], "LOCAL_SMOKE_COMPLETE")
        self.assertFalse(report["48h_sampling_complete"])
        self.assertEqual(report["host_acceptance"], "NOT_EVALUATED")
        self.assertFalse(report["external_execution_proven"])

    def test_host_duration_boundary_has_no_host_pass(self):
        run = copy.deepcopy(self.run)
        run["config"].update(scope="host", target_seconds=172800)
        self.assertEqual(soak.make_report(run, [self.row(172799)])["sampler_status"], "IN_PROGRESS")
        report = soak.make_report(run, [self.row(172800)])
        self.assertEqual(report["sampler_status"], "SAMPLING_COMPLETE_PENDING_DRILLS")
        self.assertEqual(report["host_acceptance"], "NOT_EVALUATED")

    def test_clock_jump_uses_monotonic_not_forward_wall_clock(self):
        current = {"wall": 200000, "monotonic": 101, "boot_id": "boot-a"}
        seconds, flags = soak.advance_clock(self.clock, current, 60)
        self.assertEqual(seconds, 1)
        self.assertIn("wall_clock_step", flags)

    def test_reboot_and_sample_gap_are_explicit(self):
        current = {"wall": 1600, "monotonic": 2, "boot_id": "boot-b"}
        seconds, flags = soak.advance_clock(self.clock, current, 60)
        self.assertEqual(seconds, 600)
        self.assertIn("reboot_or_unknown_boot_clock_gap", flags)
        self.assertIn("sampling_gap", flags)
        current["wall"] = 900
        self.assertEqual(soak.advance_clock(self.clock, current, 60)[0], 0)

    def test_resume_requires_identical_parameters(self):
        resumed = soak.initialize(self.folder, Path("/source"), Path("/state"), "local-smoke", 48, 60, 5, 2)
        self.assertEqual(resumed["run_id"], self.run["run_id"])
        with self.assertRaises(ValueError):
            soak.initialize(self.folder, Path("/source"), Path("/state"), "local-smoke", 48, 61, 5, 2)

    def test_partial_tail_is_preserved_and_complete_hash_chain_checked(self):
        rows = []
        soak.append_record(self.folder, self.run, rows, self.row())
        with open(self.folder / "samples.jsonl", "ab") as stream:
            stream.write(b'{"interrupted":')
        loaded, partial = soak.records(self.folder, self.run, repair=True)
        self.assertTrue(partial)
        self.assertEqual(len(loaded), 1)
        tails = list(self.folder.glob("interrupted-tail-*.bin"))
        self.assertEqual(tails[0].read_bytes(), b'{"interrupted":')
        self.assertEqual((self.folder / "samples.jsonl").stat().st_mode & 0o777, 0o600)
        raw = (self.folder / "samples.jsonl").read_text().replace('"elapsed_seconds": 5', '"elapsed_seconds": 500')
        (self.folder / "samples.jsonl").write_text(raw)
        with self.assertRaises(ValueError):
            soak.records(self.folder, self.run)

    def test_crash_after_enqueue_reuses_exact_probe_id_and_payload(self):
        calls = []
        def api(source, state, *args):
            if args[0] == "enqueue":
                calls.append(args)
                return {"id": args[args.index("--id") + 1], "created": len(calls) == 1}
            return {"supervisor": {"running": True}}
        with mock.patch.object(soak, "upstream", side_effect=api), \
                mock.patch.object(soak, "verify_source", return_value=Path("/source")), \
                mock.patch.object(soak, "probe_counts", return_value={"done": 1, "dead": 0, "queued": 0, "leased": 0}), \
                mock.patch.object(soak, "append_record", side_effect=RuntimeError("simulated sudden exit")):
            with self.assertRaises(RuntimeError):
                soak.sample(self.folder, self.run, [], Path("/source"), Path("/state"), True)
        with mock.patch.object(soak, "upstream", side_effect=api), \
                mock.patch.object(soak, "verify_source", return_value=Path("/source")), \
                mock.patch.object(soak, "probe_counts", return_value={"done": 1, "dead": 0, "queued": 0, "leased": 0}):
            soak.sample(self.folder, self.run, [], Path("/source"), Path("/state"), False)
        self.assertEqual(calls[0], calls[1])
        self.assertFalse(soak.read_json(self.folder / "checkpoint.json")["pending"])

    def test_source_drift_is_recorded_before_any_runtime_execution(self):
        with mock.patch.object(soak, "verify_source", side_effect=ValueError("source mismatch")), \
                mock.patch.object(soak, "upstream") as execute:
            row = soak.sample(self.folder, self.run, [], Path("/source"), Path("/state"), True)
        execute.assert_not_called()
        self.assertFalse(row["pinned_source_valid"])
        self.assertTrue(row["errors"])

    def test_clock_uncertainty_cannot_claim_verified_48h_sampling(self):
        run = copy.deepcopy(self.run)
        run["config"].update(scope="host", target_seconds=172800)
        row = self.row(172800)
        row["clock_flags"] = ["reboot_or_unknown_boot_clock_gap"]
        report = soak.make_report(run, [row])
        self.assertTrue(report["48h_duration_accounted"])
        self.assertFalse(report["48h_sampling_complete"])

    def test_failed_dead_missing_and_pending_probes_do_not_pass(self):
        for states in ({"dead": 1}, {"done": 0}, {"queued": 1}, {"leased": 1}):
            report = soak.make_report(self.run, [self.row(states=states)])
            self.assertEqual(report["sampler_status"], "SAMPLING_COMPLETE_WITH_FAILURES")
        row = self.row()
        row["errors"] = ["TimeoutExpired"]
        self.assertEqual(soak.make_report(self.run, [row])["sampler_status"], "SAMPLING_COMPLETE_WITH_FAILURES")

    def test_symlinks_and_loose_permissions_are_refused(self):
        link = self.folder / "link"
        link.symlink_to(self.folder, target_is_directory=True)
        with self.assertRaises(ValueError):
            soak.private_dir(link)
        bad = self.folder / "bad"
        bad.mkdir(mode=0o755)
        # The check runner deliberately uses umask 077; make this negative
        # fixture loose explicitly rather than relying on the caller's umask.
        bad.chmod(0o755)
        with self.assertRaises(ValueError):
            soak.private_dir(bad)


if __name__ == "__main__":
    unittest.main()
