"""F1 persistent runtime: durable queue, fencing, watchdog, breaker, supervisor.

The process tests kill real worker and supervisor processes with SIGKILL and check
the task log for lost and repeated steps.
"""
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from engineering_os import runtime as rt

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = "tests.test_runtime:HANDLERS"


def steps(ctx):
    """Write ``steps`` numbered lines to ``log``, resuming from the checkpoint.

    A line is appended before its checkpoint is saved, so a crash between the two
    repeats the step; reading the log first makes the step idempotent.
    """
    payload = ctx.payload
    log = pathlib.Path(payload["log"])
    for step in range((ctx.checkpoint or {}).get("next", 0), int(payload["steps"])):
        line = "%s %d" % (ctx.key, step)
        if line not in (log.read_text().splitlines() if log.exists() else []):
            with open(log, "a") as stream:
                stream.write(line + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        ctx.save({"next": step + 1})
        time.sleep(float(payload.get("pause", 0)))
    return {"steps": int(payload["steps"])}


def hang(ctx):
    time.sleep(3600)


HANDLERS = {"steps": steps, "hang": hang}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="f1rt-"))
        os.chmod(self.dir, 0o700)
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.state = self.dir / "state"
        self.clock = Clock()

    def open(self, **options):
        runtime = rt.Runtime(self.state, clock=self.clock, **options)
        self.addCleanup(runtime.close)
        return runtime


class StoreTests(Base):
    def test_state_directory_must_be_private_and_outside_git(self):
        with self.assertRaises(rt.RuntimeError_):
            rt.safe_state_dir(ROOT / "runtime-state")
        loose = self.dir / "loose"
        loose.mkdir(mode=0o755)
        os.chmod(loose, 0o755)
        with self.assertRaises(rt.RuntimeError_):
            rt.safe_state_dir(loose)
        link = self.dir / "link"
        link.symlink_to(self.state)
        self.open()
        with self.assertRaises(rt.RuntimeError_):
            rt.safe_state_dir(link)
        with self.assertRaises(rt.RuntimeError_):
            rt.Runtime(self.dir / "absent", create=False)
        self.assertFalse((self.dir / "absent").exists(), "a read does not create state")
        self.open()
        self.assertEqual(os.stat(self.state / "runtime.db").st_mode & 0o777, 0o600)

    def test_enqueue_is_idempotent_and_refuses_a_changed_body(self):
        runtime = self.open()
        self.assertTrue(runtime.enqueue("noop", {"a": 1}, task_id="k1")["created"])
        self.assertFalse(runtime.enqueue("noop", {"a": 1}, task_id="k1")["created"])
        with self.assertRaises(rt.RuntimeError_):
            runtime.enqueue("noop", {"a": 2}, task_id="k1")
        self.assertEqual(runtime.status()["tasks"]["queued"], 1)

    def test_a_task_survives_reopening_the_database(self):
        first = rt.Runtime(self.state, clock=self.clock)
        first.enqueue("noop", {"n": 1}, task_id="k1")
        lease = first.lease("w1")
        first.checkpoint("k1", "w1", lease["token"], {"next": 3})
        first.close()
        second = self.open()
        self.clock.now += 100
        self.assertEqual(second.reap(), ["k1"])
        again = second.lease("w2")
        self.assertEqual((again["id"], again["checkpoint"], again["attempt"]), ("k1", {"next": 3}, 2))

    def test_one_task_is_leased_to_one_worker_in_order(self):
        runtime = self.open()
        for name in ("a", "b"):
            runtime.enqueue("noop", task_id=name)
            self.clock.now += 1
        self.assertEqual(runtime.lease("w1")["id"], "a")
        self.assertEqual(runtime.lease("w2")["id"], "b")
        self.assertIsNone(runtime.lease("w3"))

    def test_a_stale_token_cannot_checkpoint_complete_or_fail(self):
        runtime = self.open()
        runtime.enqueue("noop", task_id="k1")
        old = runtime.lease("w1", ttl=5)
        self.clock.now += 6
        runtime.reap()
        new = runtime.lease("w2", ttl=5)
        for call in (lambda: runtime.complete("k1", "w1", old["token"], 1),
                     lambda: runtime.checkpoint("k1", "w1", old["token"], {}),
                     lambda: runtime.heartbeat("k1", "w1", old["token"]),
                     lambda: runtime.fail("k1", "w1", old["token"], "late")):
            with self.assertRaises(rt.LeaseLost):
                call()
        runtime.complete("k1", "w2", new["token"], {"by": "w2"})
        self.assertEqual(runtime.task("k1")["result"], {"by": "w2"})
        with self.assertRaises(rt.LeaseLost):
            runtime.complete("k1", "w2", new["token"], {"by": "again"})
        self.assertEqual(len(runtime.events("done")), 1)

    def test_heartbeat_keeps_a_lease_from_the_watchdog(self):
        runtime = self.open()
        runtime.enqueue("noop", task_id="k1")
        lease = runtime.lease("w1", ttl=5)
        self.clock.now += 4
        runtime.heartbeat("k1", "w1", lease["token"], ttl=5)
        self.clock.now += 4
        self.assertEqual(runtime.reap(), [])
        self.clock.now += 2
        self.assertEqual(runtime.reap(), ["k1"])

    def test_failures_back_off_then_the_task_is_dead_and_kept(self):
        runtime = self.open(breaker_threshold=99)
        runtime.enqueue("fail", task_id="k1", max_attempts=2)
        first = runtime.lease("w1")
        runtime.fail("k1", "w1", first["token"], "boom", backoff=10)
        self.assertIsNone(runtime.lease("w1"))
        self.clock.now += 10
        second = runtime.lease("w1")
        runtime.fail("k1", "w1", second["token"], "boom again")
        task = runtime.task("k1")
        self.assertEqual((task["state"], task["error"], task["attempts"]), ("dead", "boom again", 2))
        self.clock.now += 10000
        self.assertIsNone(runtime.lease("w1"))

    def test_a_task_that_keeps_killing_its_worker_ends_dead(self):
        runtime = self.open()
        runtime.enqueue("noop", task_id="poison", max_attempts=2)
        for _ in range(2):
            runtime.lease("w1", ttl=1)
            self.clock.now += 2
            runtime.reap()
        self.assertEqual(runtime.task("poison")["state"], "dead")

    def test_circuit_breaker_opens_cools_down_probes_and_closes(self):
        runtime = self.open(breaker_threshold=2, breaker_cooldown=30)
        for name in ("a", "b", "c", "d"):
            runtime.enqueue("flaky", task_id=name)
            self.clock.now += 1
        runtime.enqueue("other", task_id="z")
        for name in ("a", "b"):
            lease = runtime.lease("w1", {"flaky"})
            self.assertEqual(lease["id"], name)
            runtime.fail(name, "w1", lease["token"], "down", backoff=1000)
        self.assertEqual(runtime.status()["breakers"][0]["state"], "open")
        self.assertEqual(runtime.lease("w1")["id"], "z", "another kind is not blocked")
        self.assertIsNone(runtime.lease("w1"))
        self.clock.now += 30
        probe = runtime.lease("w1")
        self.assertEqual(probe["id"], "c")
        self.assertIsNone(runtime.lease("w2"), "only one probe while half open")
        runtime.complete("c", "w1", probe["token"])
        self.assertEqual(runtime.status()["breakers"], [])
        self.assertEqual(runtime.lease("w2")["id"], "d")

    def test_a_failed_probe_reopens_the_breaker(self):
        runtime = self.open(breaker_threshold=1, breaker_cooldown=30)
        runtime.enqueue("flaky", task_id="a")
        runtime.enqueue("flaky", task_id="b")
        lease = runtime.lease("w1")
        runtime.fail("a", "w1", lease["token"], "down", backoff=1000)
        self.clock.now += 30
        probe = runtime.lease("w1")
        self.clock.now += 100
        runtime.reap()
        self.assertEqual(probe["id"], "b")
        self.assertEqual(runtime.status()["breakers"][0]["state"], "open")
        self.assertIsNone(runtime.lease("w1"))

    def test_generated_ids_cannot_be_taken_by_a_caller(self):
        runtime = self.open()
        with self.assertRaises(rt.RuntimeError_):
            runtime.enqueue("noop", task_id="t00000001")
        self.assertEqual([runtime.enqueue("noop")["id"] for _ in range(2)], ["t00000001", "t00000002"])

    def test_a_queued_task_of_an_unknown_kind_is_dead_lettered_by_the_watchdog(self):
        runtime = self.open()
        runtime.enqueue("typo", task_id="k1")
        runtime.enqueue("noop", task_id="k2")
        runtime.reap(known_kinds={"noop"})
        self.assertEqual((runtime.task("k1")["state"], runtime.task("k2")["state"]), ("dead", "queued"))
        self.assertIn("typo", runtime.task("k1")["error"])

    def test_a_handler_cannot_hold_a_lease_past_max_run(self):
        runtime = self.open()
        runtime.enqueue("noop", task_id="k1", max_run=10, max_attempts=1)
        lease = runtime.lease("w1", ttl=6)
        self.clock.now += 5
        runtime.heartbeat("k1", "w1", lease["token"], ttl=6)
        self.assertEqual(runtime.task("k1")["lease_expires"], 1010.0, "the lease is capped at max_run")
        self.clock.now += 5
        with self.assertRaises(rt.LeaseLost):
            runtime.heartbeat("k1", "w1", lease["token"], ttl=6)
        self.assertEqual(runtime.reap(), ["k1"])
        self.assertEqual(runtime.task("k1")["state"], "dead")

    def test_a_short_max_run_is_enforced_without_any_heartbeat(self):
        runtime = self.open()
        runtime.enqueue("noop", task_id="k1", max_run=1, max_attempts=2)
        lease = runtime.lease("w1", ttl=30)
        self.assertEqual(runtime.task("k1")["lease_expires"], 1001.0, "the first lease is capped at max_run")
        self.clock.now += 5
        for call in (lambda: runtime.complete("k1", "w1", lease["token"], "late"),
                     lambda: runtime.checkpoint("k1", "w1", lease["token"], {"late": True})):
            with self.assertRaises(rt.LeaseLost):
                call()
        self.assertEqual(runtime.reap(), ["k1"])
        task = runtime.task("k1")
        self.assertEqual((task["state"], task["result"], task["checkpoint"]), ("queued", None, None))

    def test_restart_delay_is_bounded_for_any_restart_count(self):
        self.assertEqual([rt.restart_delay(n) for n in (1, 2, 7, 1024, 10 ** 6)], [0.5, 1.0, 30.0, 30.0, 30.0])

    def test_leasing_one_task_reads_one_body_from_a_large_backlog(self):
        runtime = self.open(breaker_threshold=1, breaker_cooldown=1000)
        for index in range(300):
            runtime.enqueue("bulk" if index else "flaky", {"blob": "x" * 2000}, task_id="k%03d" % index)
            self.clock.now += 0.001
        first = runtime.lease("w1")
        runtime.fail("k000", "w1", first["token"], "down", backoff=1)
        self.clock.now += 5
        statements = []
        runtime.db.set_trace_callback(statements.append)
        lease = runtime.lease("w2")
        runtime.db.set_trace_callback(None)
        self.assertEqual(lease["id"], "k001", "the open kind is skipped and the oldest other task is taken")
        self.assertEqual(sum("SELECT * FROM tasks" in text for text in statements), 1)
        self.assertEqual(runtime.lease("w3", {"flaky"}), None)

    def test_tasks_leased_before_the_breaker_opened_do_not_move_it(self):
        runtime = self.open(breaker_threshold=2, breaker_cooldown=30)
        for name in ("a", "b", "c", "d", "e", "f"):
            runtime.enqueue("flaky", task_id=name)
            self.clock.now += 1
        leases = {name: runtime.lease("w-" + name) for name in ("a", "b", "c", "d")}
        for name in ("a", "b"):
            runtime.fail(name, "w-" + name, leases[name]["token"], "down", backoff=1000)
        runtime.complete("c", "w-c", leases["c"]["token"])
        self.assertEqual(runtime.status()["breakers"][0]["state"], "open", "a late success does not close it")
        self.clock.now += 30
        probe = runtime.lease("w1")
        self.assertEqual(probe["id"], "e")
        runtime.fail("d", "w-d", leases["d"]["token"], "down", backoff=1000)
        self.assertEqual(runtime.status()["breakers"][0]["state"], "half_open", "a late failure does not reopen it")
        self.clock.now += 100
        self.assertIsNone(runtime.lease("w2"), "still exactly one probe")
        runtime.complete("e", "w1", probe["token"])
        self.assertEqual(runtime.lease("w2")["id"], "f")

    def test_a_lock_token_is_never_issued_twice(self):
        runtime = self.open()
        self.assertEqual(runtime.acquire("deploy", "a", ttl=10), 1)
        self.assertTrue(runtime.release("deploy", "a"))
        self.assertEqual(runtime.acquire("deploy", "b", ttl=10), 2)
        self.clock.now += 11
        self.assertEqual(runtime.acquire("deploy", "a", ttl=10), 3)
        self.assertTrue(runtime.release("deploy", "a"))
        self.assertFalse(runtime.release("deploy", "a"))
        self.assertEqual(runtime.acquire("deploy", "a", ttl=10), 4)
        self.clock.now += 11
        self.assertEqual(runtime.acquire("deploy", "a", ttl=10), 5, "an expired lock is a new acquisition")

    def test_lock_excludes_expires_and_fences(self):
        runtime = self.open()
        self.assertEqual(runtime.acquire("deploy", "a", ttl=10), 1)
        self.assertIsNone(runtime.acquire("deploy", "b", ttl=10))
        self.assertEqual(runtime.acquire("deploy", "a", ttl=10), 1, "renewal keeps the token")
        self.clock.now += 11
        self.assertEqual(runtime.acquire("deploy", "b", ttl=10), 2)
        self.assertFalse(runtime.release("deploy", "a"))
        self.assertTrue(runtime.release("deploy", "b"))

    def test_status_reports_measured_values_and_none_when_unmeasured(self):
        runtime = self.open()
        empty = runtime.status()
        self.assertIsNone(empty["latency_seconds"]["total"]["p95"])
        self.assertIsNone(empty["recovery"]["mttr_seconds"])
        self.assertFalse(empty["supervisor"]["running"])
        self.assertIsNone(empty["supervisor"]["uptime_seconds"])
        self.assertIsNone(empty["supervisor"]["availability"])
        self.assertIn("not measured", rt.render(empty, {"version": "x", "sha": None}))
        self.assertFalse(empty["cost"]["measured"])
        for index, seconds in enumerate((1, 2, 3, 4)):
            runtime.enqueue("noop", task_id="k%d" % index)
            lease = runtime.lease("w1")
            self.clock.now += seconds
            runtime.complete(lease["id"], "w1", lease["token"])
        spread = runtime.status()["latency_seconds"]["run"]
        self.assertEqual((spread["samples"], spread["p50"], spread["p95"]), (4, 2.0, 4.0))

    def test_recovery_time_and_supervisor_outage_are_measured(self):
        runtime = self.open()
        runtime.supervisor_beat("s1", 1.0)
        runtime.enqueue("noop", task_id="k1")
        runtime.lease("w1", ttl=5)
        self.clock.now += 20
        runtime.supervisor_beat("s2", 1.0)
        runtime.reap()
        self.clock.now += 1
        lease = runtime.lease("w2")
        runtime.complete("k1", "w2", lease["token"])
        status = runtime.status()
        self.assertEqual(status["recovery"]["mttr_seconds"], 21.0)
        self.assertEqual(status["supervisor"]["outages"], 1)
        self.assertEqual(status["supervisor"]["outage_seconds"], 20.0)
        self.assertAlmostEqual(status["supervisor"]["availability"], 1 / 21)
        self.assertIn("MTTR 21.000s", rt.render(status, {"version": "x", "sha": None}))

    def test_percentile_is_nearest_rank(self):
        self.assertIsNone(rt.percentile([], 0.5))
        self.assertEqual(rt.percentile(list(range(1, 101)), 0.95), 95)
        self.assertEqual(rt.percentile([7], 0.95), 7)


def spawn(state, *args):
    return subprocess.Popen([sys.executable, "-m", "engineering_os.runtime", "--state-dir", str(state), *args],
                            cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)


def wait_for(check, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.05)
    return check()


class ProcessTests(Base):
    """Real processes, real SIGKILL, the real clock."""

    def setUp(self):
        super().setUp()
        self.clock = time.time
        self.log = self.dir / "steps.log"
        self.procs = []
        self.addCleanup(self.stop_all)

    def stop_all(self):
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
            proc.wait()

    def start(self, *args):
        proc = spawn(self.state, *args)
        self.procs.append(proc)
        return proc

    def lines(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def assert_exactly_once(self, tasks, steps):
        expected = sorted("%s %d" % (task, step) for task in tasks for step in range(steps))
        self.assertEqual(sorted(self.lines()), expected, "a step was lost or repeated")

    def test_cli_round_trip_in_arabic_and_english_payloads(self):
        self.open().close()
        for name, text in (("ar", "طور سديد"), ("en", "upgrade Sadeed")):
            out = subprocess.run(
                [sys.executable, "-m", "engineering_os.runtime", "--state-dir", str(self.state), "enqueue",
                 "noop", "--id", name, "--payload", json.dumps({"command": text})],
                cwd=ROOT, capture_output=True, text=True, check=True)
            self.assertTrue(json.loads(out.stdout)["created"])
        self.assertEqual(self.start("worker", "--max-tasks", "2").wait(timeout=30), 0)
        runtime = self.open()
        self.assertEqual(runtime.task("ar")["payload"], {"command": "طور سديد"})
        self.assertEqual(runtime.status()["tasks"]["done"], 2)
        shown = subprocess.run([sys.executable, "-m", "engineering_os.runtime", "--state-dir", str(self.state),
                                "status", "--json"], cwd=ROOT, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(shown.stdout)["source"]["version"],
                         (ROOT / "engineering_os" / "VERSION").read_text().strip())

    def test_a_killed_worker_is_replaced_and_the_task_resumes_from_its_checkpoint(self):
        runtime = self.open()
        runtime.enqueue("steps", {"log": str(self.log), "steps": 12, "pause": 0.1}, task_id="job")
        first = self.start("worker", "--ttl", "1", "--id", "w1", "--handlers", SPEC)
        self.assertTrue(wait_for(lambda: len(self.lines()) >= 4))
        first.send_signal(signal.SIGKILL)
        first.wait()
        before = runtime.task("job")
        self.assertEqual(before["state"], "leased")
        self.assertGreaterEqual(before["checkpoint"]["next"], 3)
        self.assertTrue(wait_for(lambda: runtime.reap() or runtime.task("job")["state"] == "queued", 10))
        self.assertEqual(self.start("worker", "--ttl", "1", "--id", "w2", "--max-tasks", "1", "--handlers", SPEC).wait(timeout=30), 0)
        task = runtime.task("job")
        self.assertEqual((task["state"], task["attempts"], task["result"]), ("done", 2, {"steps": 12}))
        self.assert_exactly_once(["job"], 12)
        recovery = runtime.status()["recovery"]
        self.assertEqual((recovery["recovered"], recovery["resumed"]), (1, 1))
        self.assertGreater(recovery["mttr_seconds"], 0)

    def test_supervisor_restarts_killed_workers_and_survives_its_own_kill(self):
        runtime = self.open()
        tasks = ["job%d" % index for index in range(6)]
        for task in tasks:
            runtime.enqueue("steps", {"log": str(self.log), "steps": 8, "pause": 0.05}, task_id=task)
        supervisor = self.start("supervise", "--workers", "2", "--interval", "0.2", "--ttl", "1", "--handlers", SPEC)
        self.assertTrue(wait_for(lambda: len(self.lines()) >= 5))
        victims = [row["pid"] for row in runtime.db.execute("SELECT pid FROM workers WHERE state='alive'")]
        self.assertTrue(victims)
        for pid in victims:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.assertTrue(wait_for(lambda: runtime.events("worker_exit")), "the supervisor saw the exits")
        self.assertTrue(wait_for(lambda: len(self.lines()) >= 20))
        # the supervisor dies; half of its workers are killed, the rest must leave on their own
        orphans = [row["pid"] for row in runtime.db.execute("SELECT pid FROM workers WHERE state='alive'")]
        supervisor.send_signal(signal.SIGKILL)
        supervisor.wait()

        def gone(pid):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            return pathlib.Path("/proc/%d/stat" % pid).read_text().split(") ")[-1][0] == "Z"

        living = [pid for pid in orphans if not gone(pid)]
        self.assertTrue(living, "the supervisor had running workers")
        os.kill(living[0], signal.SIGKILL)
        self.assertTrue(wait_for(lambda: all(gone(pid) for pid in orphans), 20), "a worker outlived its supervisor")
        self.assertTrue(wait_for(lambda: not runtime.status()["supervisor"]["running"], 10))
        restarted = self.start("supervise", "--workers", "2", "--interval", "0.2", "--ttl", "1", "--handlers", SPEC)
        self.assertTrue(wait_for(lambda: runtime.status()["tasks"]["done"] == len(tasks), 60))
        status = runtime.status()
        self.assertEqual(status["tasks"], {"queued": 0, "leased": 0, "done": 6, "dead": 0})
        self.assert_exactly_once(tasks, 8)
        self.assertEqual(status["supervisor"]["outages"], 1)
        self.assertGreater(status["supervisor"]["outage_seconds"], 0)
        self.assertTrue(status["supervisor"]["running"])
        restarted.send_signal(signal.SIGTERM)
        self.assertEqual(restarted.wait(timeout=20), 0)

    def test_a_hung_handler_loses_its_task_and_an_unknown_kind_is_dead_lettered(self):
        runtime = self.open()
        runtime.enqueue("hang", task_id="stuck", max_run=1.5, max_attempts=1)
        runtime.enqueue("typo", task_id="unknown")
        self.start("supervise", "--workers", "1", "--interval", "0.2", "--ttl", "1", "--handlers", SPEC)
        self.assertTrue(wait_for(lambda: runtime.task("stuck")["state"] == "dead", 30))
        self.assertEqual(runtime.task("unknown")["state"], "dead")

    def test_a_standby_supervisor_takes_over_when_the_active_one_is_killed(self):
        runtime = self.open()
        active = self.start("supervise", "--workers", "1", "--interval", "0.2", "--ttl", "1")
        self.assertTrue(wait_for(lambda: runtime.meta("supervisor_owner")))
        first_owner = runtime.meta("supervisor_owner")
        self.start("supervise", "--workers", "1", "--interval", "0.2", "--ttl", "1")
        time.sleep(1.0)
        self.assertEqual(runtime.meta("supervisor_owner"), first_owner, "the standby does not take a held lock")
        active.send_signal(signal.SIGKILL)
        active.wait()
        self.assertTrue(wait_for(lambda: runtime.meta("supervisor_owner") != first_owner, 20))
        runtime.enqueue("noop", task_id="after-failover")
        self.assertTrue(wait_for(lambda: runtime.task("after-failover")["state"] == "done", 30))


if __name__ == "__main__":
    unittest.main()
