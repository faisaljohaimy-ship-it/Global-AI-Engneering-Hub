"""Re-check 3 of the schema loader (recheck-upgrade-3 N2, N1, N3).

N2: the address-space window of the earlier fix was lowered inside the engine process, so one statement
(133 one-megabyte ``randomblob`` values, then a ``LIKE`` with 24,990 ``%``) left the main thread's stack no
room to grow and the read-only audit died with SIGSEGV (rc 139). The throwaway database now lives in a loader
process of its own (``detectors.SCHEMA_LOADER``): every statement of a target script and of the caller runs
there, and a statement that exhausts the loader ends only the loader, which the engine reports as the refusal
``memory limit``. Every form a resource exhaustion takes (MemoryError, SQLITE_NOMEM by name or code, an
"out of memory" message, a killed loader) is that refusal on every platform, never a ``schema-error``.

N1: the schema connection kept Python's 128-entry statement cache, so every prepared statement stayed in memory
while each one stayed under its own bound: a 0.9 MB schema (nested views over a 900 KB literal, then 50
``SELECT ... LIMIT 0``) held 1.4 GB, and so did 50 SQL literals in a ``.py`` file that the detectors EXPLAIN. The
loader now has no statement cache, checks the measured growth after every statement as well (a statement of
fewer than 100 instructions never reaches the progress handler), and its whole address space is capped at its
start size + ``SQL_LOADER_ADDRESS``.

N3: the lowered RLIMIT_AS was process-wide while a statement ran: another thread's allocations failed and a child
spawned then kept the low limit for life. The window is now the loader's own; the engine's limits never change.
"""

import errno
import json
import pathlib
import re
import resource
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

from engineering_os import detectors

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "upgrade" / "taskapp"
CAP_MIB = 1024  # each hostile case runs in a child under this RLIMIT_AS, which the loader inherits
BUDGET_KIB = ((detectors.SQL_ADDRESS_HEADROOM >> 20) + 32) << 10  # the loader's peak growth for one refused statement
REFUSED = {"memory limit", "time limit"}  # a slow host can reach the time bound first; either is a clean refusal
WIDE = "printf('%.*c', 999000, '{i}')"


def blobs_then_like(count):
    """The reviewer's statement (work/recheck-upgrade-3/scripts/gen_v3.py): blobs fill the window, LIKE recurses."""
    like = "printf('%.*c', 24995 + (random() & 0), 'a') LIKE '" + "%a" * 24990 + "'"
    return "SELECT " + ", ".join(["randomblob(999000)"] * count) + f", {like};\n"


def nested_arguments():
    """999 one-megabyte arguments in one expression, at most 100 per function: valid where SQLite allows only 127."""
    inner = ("max(" + ", ".join(WIDE.format(i=(k + i) % 10) for i in range(100)) + ")" for k in range(10))
    return "CREATE TABLE t(x); INSERT INTO t SELECT length(max(" + ", ".join(inner) + "));"


LOAD = """
import json, pathlib, resource, sys
cap = int(sys.argv[3]) << 20
resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
sys.path.insert(0, sys.argv[2])
from engineering_os import detectors
limit = resource.getrlimit(resource.RLIMIT_AS)
conn, problems = detectors.schema_memory(pathlib.Path(sys.argv[1]), sys.argv[4:])
stopped = conn.stopped
conn.close()
print(json.dumps({"problems": problems, "stopped": stopped, "peak_kib": conn.peak_growth_kib,
                  "limit_unchanged": resource.getrlimit(resource.RLIMIT_AS) == limit}))
"""
AUDIT = """
import json, pathlib, resource, sys
cap = int(sys.argv[3]) << 20
resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
sys.path.insert(0, sys.argv[2])
from engineering_os.upgrade_engine import upgrade
base = pathlib.Path(sys.argv[1])
result = upgrade(base / "target", command="Audit the task management system", workdir=base / "wd", now=1800000000,
                 environ={"GAIE_HOME": str(base / "home")})
rows = [row for row in result["audit"]["findings"] + result["audit"]["opportunities"] if row["kind"] == "unsafe-schema-sql"]
print(json.dumps({"status": result["status"], "refused": sorted({r for row in rows for r in row["evidence"]["refused"]}),
                  "paths": sorted({row.get("path") or row["location"]["path"] for row in rows})}))
"""
# The reviewer's N2 statement recurses through a 49,980-byte LIKE pattern; since recheck-upgrade-4 R1 the loader refuses
# a pattern past SQL_LIKE_PATTERN_LIMIT before it runs ("size limit"), so the crash path is exercised at SQLite's own
# default pattern bound (50,000 bytes), and the default bound is checked too.
WIDE_LIKE = "detectors.SQL_LIKE_PATTERN_LIMIT = 50_000\n"
# A loader that ends itself, or hangs, on a marker: the engine's side of a crash, made deterministic.
CRASH, HANG = "gaie-test-crash", "gaie-test-hang"
SCRIPT_LINE = "                    bounded(conn.execute, statement).close()  # to its first row; rows are never read\n"
CALLER_LINE = "                cursor = bounded(conn.execute, message[\"sql\"], params)\n"


def hostile_loader():
    marker = (f"if {CRASH!r} in {{}}:\n    os.kill(os.getpid(), 11)\nif {HANG!r} in {{}}:\n    time.sleep(3600)\n")
    loader = detectors.SCHEMA_LOADER
    assert loader.count(SCRIPT_LINE) == 1 and loader.count(CALLER_LINE) == 1, "the loader's statement lines moved"
    script = "".join(" " * 20 + line + "\n" for line in marker.format("statement", "statement").splitlines())
    caller = "".join(" " * 16 + line + "\n" for line in marker.format('message["sql"]', 'message["sql"]').splitlines())
    return loader.replace(SCRIPT_LINE, script + SCRIPT_LINE).replace(CALLER_LINE, caller + CALLER_LINE)


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="gaie-f4-", dir="/tmp")
        self.base = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        (self.base / name).write_text(text, encoding="utf-8")
        return name

    def child(self, names, cap=CAP_MIB, script=LOAD):
        done = subprocess.run([sys.executable, "-I", "-c", script, str(self.base), str(ROOT), str(cap), *names],
                              capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])  # the engine's process never dies
        return json.loads(done.stdout)


class CrashIsARefusal(_Base):
    @unittest.skipUnless(detectors._process_memory()[1] is not None, "the address-space window needs /proc/self/statm")
    def test_the_reviewers_statement_at_132_to_134_blobs_is_refused_never_a_crash(self):
        wide = LOAD.replace("from engineering_os import detectors\n", "from engineering_os import detectors\n" + WIDE_LIKE)
        self.assertNotEqual(wide, LOAD)
        for count in (132, 133, 134):
            with self.subTest(blobs=count):
                result = self.child([self.write(f"s{count}.sql", blobs_then_like(count))], script=wide)
                self.assertEqual([(p["path"], p["kind"]) for p in result["problems"]], [(f"s{count}.sql", "unsafe-schema-sql")])
                refused = set(result["problems"][0]["refused"])
                self.assertTrue(refused and refused <= REFUSED, result["problems"])
                self.assertIn("MiB", result["problems"][0]["error"])  # the bounds are stated
                self.assertTrue(result["limit_unchanged"])  # the engine's own RLIMIT_AS is never lowered

    def test_the_default_like_bound_refuses_the_pattern_without_stopping_the_loader(self):
        # Isolate the size check from native allocation pressure, which can refuse the stress fixture first.
        name = self.write("pattern.sql", blobs_then_like(1))
        result = self.child([name])
        self.assertEqual([(p["path"], p["kind"], p["refused"]) for p in result["problems"]],
                         [(name, "unsafe-schema-sql", ["size limit"])])
        self.assertIsNone(result["stopped"])
        self.assertTrue(result["limit_unchanged"])

    @unittest.skipUnless(detectors._process_memory()[1] is not None, "the address-space window needs /proc/self/statm")
    def test_the_read_only_audit_of_such_a_target_ends_audited(self):
        target = self.base / "target"
        shutil.copytree(FIXTURE, target)
        with open(target / "schema.sql", "a", encoding="utf-8") as stream:
            stream.write("\n" + blobs_then_like(133))
        (self.base / "home").mkdir(mode=0o700)
        audit = AUDIT.replace("from engineering_os.upgrade_engine import upgrade\n",
                              "from engineering_os.upgrade_engine import upgrade\nfrom engineering_os import detectors\n" + WIDE_LIKE)
        self.assertNotEqual(audit, AUDIT)
        done = subprocess.run([sys.executable, "-I", "-c", audit, str(self.base), str(ROOT), str(CAP_MIB + 512)],
                              capture_output=True, text=True, timeout=600)  # audit mode runs no target code
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        result = json.loads(done.stdout)
        self.assertEqual(result["status"], "audited")
        self.assertEqual(result["paths"], ["schema.sql"])
        self.assertTrue(result["refused"] and set(result["refused"]) <= REFUSED, result)

    def test_a_loader_that_dies_is_a_refusal_and_later_scripts_are_not_loaded(self):
        names = [self.write("a.sql", "CREATE TABLE a(x);"), self.write("crash.sql", f"CREATE TABLE b(x); SELECT '{CRASH}';"),
                 self.write("c.sql", "CREATE TABLE c(x);")]
        with mock.patch.object(detectors, "SCHEMA_LOADER", hostile_loader()):
            conn, problems = detectors.schema_memory(self.base, names)
        try:
            self.assertEqual([(p["path"], p["kind"], p["refused"]) for p in problems],
                             [("crash.sql", "unsafe-schema-sql", ["memory limit"]), ("c.sql", "unsafe-schema-sql", ["memory limit"])])
            self.assertIn("killed by SIGSEGV", problems[0]["error"])
            self.assertIn("not loaded", problems[1]["error"])
            with self.assertRaises(detectors.SqlMemoryLimit):  # an sqlite3.OperationalError: what callers handle
                conn.execute("SELECT name FROM sqlite_master")
        finally:
            conn.close()
        self.assertIsNotNone(conn._process.returncode)  # reaped

    def test_a_loader_that_dies_on_a_callers_statement_raises_memory_limit(self):
        with mock.patch.object(detectors, "SCHEMA_LOADER", hostile_loader()):
            conn, problems = detectors.schema_memory(FIXTURE, ["schema.sql"])
        try:
            self.assertEqual(problems, [])
            self.assertEqual(conn.execute("SELECT count(*) FROM sqlite_master WHERE name = 'tasks'").fetchone(), (1,))
            with self.assertRaises(detectors.SqlMemoryLimit) as caught:
                conn.execute(f"EXPLAIN SELECT '{CRASH}'")
            self.assertIn("SIGSEGV", str(caught.exception))
            with self.assertRaises(detectors.sqlite3.OperationalError):
                conn.execute("SELECT 1")
        finally:
            conn.close()

    def test_a_loader_that_never_answers_is_stopped_as_a_time_limit(self):
        # recheck-upgrade-4 R1: a script's answer is awaited for its own time bound + SQL_LOADER_MARGIN_S, not the
        # 60 s start-up backstop (patched to an hour here: waiting for it would time the test out)
        name = self.write("hang.sql", f"SELECT '{HANG}';")
        with mock.patch.object(detectors, "SCHEMA_LOADER", hostile_loader()), mock.patch.object(detectors, "SQL_LOADER_TIMEOUT_S", 3600.0), \
                mock.patch.object(detectors, "SQL_TIME_LIMIT_S", 1.0), mock.patch.object(detectors, "SQL_LOADER_MARGIN_S", 1.0):
            conn, problems = detectors.schema_memory(self.base, [name])
        self.addCleanup(conn.close)
        self.assertEqual(conn.stop_reason, "time limit")
        self.assertIsNotNone(conn._process.returncode)  # the watchdog already stopped and reaped the loader
        self.assertEqual([(p["kind"], p["refused"]) for p in problems], [("unsafe-schema-sql", ["time limit"])])
        wait = re.search(r"no answer within ([0-9]+(?:\.[0-9]+)?) s and was stopped", problems[0]["error"])
        self.assertIsNotNone(wait, problems[0]["error"])
        # Parsing consumes part of the configured second, then the one-second IPC margin applies.
        self.assertGreaterEqual(float(wait[1]), 1.0)
        self.assertLessEqual(float(wait[1]), 2.0)

    def test_a_loader_that_cannot_start_fails_closed(self):
        name = self.write("schema.sql", (FIXTURE / "schema.sql").read_text(encoding="utf-8"))
        with mock.patch.object(detectors.subprocess, "Popen", side_effect=OSError(errno.EPERM, "Operation not permitted")):
            conn, problems = detectors.schema_memory(self.base, [name])
            report = detectors.detect_database(self.base, [name])
            error = detectors.explain_query(self.base, [name], "SELECT 1")
        try:
            self.assertEqual([(p["kind"], p["refused"]) for p in problems], [("unsafe-schema-sql", ["loader unavailable"])])
            self.assertIn("could not start", problems[0]["error"])
            with self.assertRaises(detectors.SqlMemoryLimit):
                conn.execute("SELECT 1")
        finally:
            conn.close()
        self.assertEqual([f["kind"] for f in report["findings"]], ["unsafe-schema-sql"])  # never read as a pass
        self.assertIn("unsafe-schema-sql", error)

    def test_a_refused_fork_is_retried(self):
        real = subprocess.Popen
        calls = []

        def popen(*args, **kwargs):
            calls.append(args)
            if len(calls) == 1:
                raise OSError(errno.EAGAIN, "Resource temporarily unavailable")
            return real(*args, **kwargs)

        with mock.patch.object(detectors.subprocess, "Popen", side_effect=popen), mock.patch.object(detectors.time, "sleep"):
            conn, problems = detectors.schema_memory(FIXTURE, ["schema.sql"])
        conn.close()
        self.assertEqual((len(calls), problems), (2, []))


class ExhaustionIsMemoryLimit(_Base):
    BOUNDS = {"memory": 64 << 20, "headroom": 128 << 20}

    def problem(self, error, **reply):
        return detectors._schema_problem("s.sql", {"error": error, "refused": [], "grown": 0, **reply}, self.BOUNDS)

    def test_every_form_of_exhaustion_is_the_memory_limit_refusal(self):
        forms = {
            "MemoryError": {"class": "MemoryError", "message": ""},
            "SqlMemoryLimit": {"class": "SqlMemoryLimit", "message": "memory limit: an allocation passed the address-space bound"},
            "SQLITE_NOMEM by name": {"class": "OperationalError", "message": "x", "errorname": "SQLITE_NOMEM", "errorcode": None},
            "SQLITE_NOMEM by code": {"class": "OperationalError", "message": "x", "errorname": None, "errorcode": 7},
            "an extended NOMEM code": {"class": "DatabaseError", "message": "x", "errorname": None, "errorcode": 7 | (1 << 8)},
            "the message alone": {"class": "OperationalError", "message": "out of memory"},
        }
        for label, error in forms.items():
            with self.subTest(label):
                problem = self.problem(error)
                self.assertEqual((problem["kind"], problem["refused"]), ("unsafe-schema-sql", ["memory limit"]))
                self.assertIn("MiB", problem["error"])
        stopped = detectors._schema_problem("s.sql", {"stopped": "memory limit", "error": {"class": "", "message": "killed by SIGKILL"}},
                                            self.BOUNDS)
        self.assertEqual((stopped["kind"], stopped["refused"]), ("unsafe-schema-sql", ["memory limit"]))

    def test_bounds_on_size_stay_size_limit_and_only_sql_errors_are_schema_errors(self):
        for error in ({"class": "DataError", "message": "string or blob too big"},
                      {"class": "OperationalError", "message": "x", "errorname": "SQLITE_TOOBIG"},
                      {"class": "OperationalError", "message": "database or disk is full", "errorname": "SQLITE_FULL"},
                      {"class": "OperationalError", "message": "x", "errorcode": 13}):
            with self.subTest(error):
                self.assertEqual(self.problem(error)["refused"], ["size limit"])
        broken = self.problem({"class": "OperationalError", "message": "no such table: t", "errorname": "SQLITE_ERROR", "errorcode": 1})
        self.assertEqual((broken["kind"], broken["refused"]), ("schema-error", []))

    @unittest.skipUnless(detectors._process_memory()[1] is not None, "the address-space window needs /proc/self/statm")
    def test_straight_line_arguments_are_refused_where_sqlite_allows_only_127(self):
        name = self.write("args.sql", nested_arguments())
        limited = detectors.SCHEMA_LOADER.replace("conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)\n",
                                                  "conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)\n"
                                                  "conn.setlimit(sqlite3.SQLITE_LIMIT_FUNCTION_ARG, 127)\n")
        self.assertNotEqual(limited, detectors.SCHEMA_LOADER)
        for label, loader in (("this build", detectors.SCHEMA_LOADER), ("a 127-argument build", limited)):
            with self.subTest(label), mock.patch.object(detectors, "SCHEMA_LOADER", loader):
                conn, problems = detectors.schema_memory(self.base, [name])
                conn.close()
                self.assertEqual([(p["kind"], p["refused"]) for p in problems], [("unsafe-schema-sql", ["memory limit"])])
                self.assertLess(conn.peak_growth_kib or 0, BUDGET_KIB)


VIEWS = ("CREATE VIEW v0 AS SELECT '" + "x" * 900_000 + "' AS c;\n"
         + "".join(f"CREATE VIEW v{k} AS SELECT * FROM v{k - 1} UNION ALL SELECT * FROM v{k - 1};\n" for k in range(1, 8)))
PEAK_KIB = 256 << 10  # the brief's bound for the loader's peak growth on the reviewer's N1 schemas (they held 1.4 GB)
AUDIT_PEAKS = """
import json, pathlib, resource, sys
cap = int(sys.argv[3]) << 20
resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
sys.path.insert(0, sys.argv[2])
from engineering_os import detectors
from engineering_os.upgrade_engine import upgrade
peaks, close = [], detectors._LoaderConnection.close
def recording(self):
    close(self)
    peaks.append(self.peak_growth_kib)
detectors._LoaderConnection.close = recording
base = pathlib.Path(sys.argv[1])
result = upgrade(base / "target", command="Audit the task management system", workdir=base / "wd", now=1800000000,
                 environ={"GAIE_HOME": str(base / "home")})
print(json.dumps({"status": result["status"], "peaks": peaks}))
"""


class NoStatementPileUp(_Base):
    def test_the_reviewers_nested_views_and_50_statements_stay_bounded(self):
        name = self.write("cache.sql", VIEWS + "".join(f"SELECT {i} AS n, * FROM v5 LIMIT 0;\n" for i in range(50)))
        result = self.child([name])  # 1 GiB cap inherited by the loader: without the fix it held about 1.4 GB
        self.assertIsInstance(result["problems"], list)
        self.assertTrue(all((p["kind"], p["refused"]) == ("unsafe-schema-sql", ["memory limit"]) for p in result["problems"]),
                        result["problems"])  # it loads here; a refusal at the bound is acceptable, more memory is not
        self.assertIsNotNone(result["peak_kib"], result)
        self.assertLess(result["peak_kib"], PEAK_KIB)

    def test_sql_literals_in_a_python_file_stay_bounded_in_the_read_only_audit(self):
        target = self.base / "target"
        shutil.copytree(FIXTURE, target)
        with open(target / "schema.sql", "a", encoding="utf-8") as stream:
            stream.write("\n" + VIEWS)
        (target / "reports.py").write_text('"""Report queries."""\n' + "".join(f'Q{i} = "SELECT {i} AS n, * FROM v5"\n' for i in range(50)),
                                           encoding="utf-8")
        (self.base / "home").mkdir(mode=0o700)
        done = subprocess.run([sys.executable, "-I", "-c", AUDIT_PEAKS, str(self.base), str(ROOT), str(CAP_MIB + 512)],
                              capture_output=True, text=True, timeout=600)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        result = json.loads(done.stdout)
        self.assertEqual(result["status"], "audited")
        self.assertTrue(result["peaks"], result)  # the detectors and the query audit each loaded the schema
        self.assertLess(max(peak or 0 for peak in result["peaks"]), PEAK_KIB, result)

    def test_growth_is_checked_after_every_statement(self):
        name = self.write("views.sql", "".join(f"CREATE VIEW w{i} AS SELECT '" + "x" * 300_000 + f"' AS c{i};\n" for i in range(3)))
        with mock.patch.object(detectors, "SQL_PROGRESS_STEP", 10 ** 9), mock.patch.object(detectors, "SQL_MEMORY_LIMIT", 256 << 10):
            conn, problems = detectors.schema_memory(self.base, [name])  # the progress handler never runs here
        try:
            self.assertEqual([(p["kind"], p["refused"]) for p in problems], [("unsafe-schema-sql", ["memory limit"])])
            self.assertIn("measured growth", problems[0]["error"])
        finally:
            conn.close()
        conn, problems = detectors.schema_memory(self.base, [name])
        conn.close()
        self.assertEqual(problems, [])  # the same views load within the documented 64 MiB

    @unittest.skipUnless(detectors._process_memory()[1] is not None, "the address-space caps need /proc/self/statm")
    def test_the_loaders_whole_address_space_is_capped(self):
        name = self.write("wide.sql", "CREATE TABLE t(x); INSERT INTO t SELECT length(max("
                          + ", ".join(WIDE.format(i=i % 10) for i in range(20)) + "));")
        with mock.patch.object(detectors, "SQL_LOADER_ADDRESS", 4 << 20):
            conn, problems = detectors.schema_memory(self.base, [name])  # 20 MB of values; the window alone allows 128 MiB
            try:
                limits = pathlib.Path(f"/proc/{conn._process.pid}/limits").read_text(encoding="ascii")
            finally:
                conn.close()
        self.assertEqual([(p["kind"], p["refused"]) for p in problems], [("unsafe-schema-sql", ["memory limit"])])
        hard = next(line.split()[4] for line in limits.splitlines() if line.startswith("Max address space"))
        self.assertNotEqual(hard, "unlimited")
        conn, problems = detectors.schema_memory(self.base, [name])
        conn.close()
        self.assertEqual(problems, [])  # within the documented 256 MiB it loads


class EngineLimitsUntouched(_Base):
    @unittest.skipUnless(pathlib.Path("/proc/self/limits").is_file(), "the loader's limits are read from /proc")
    def test_other_threads_and_children_never_meet_the_statement_window(self):
        name = self.write("long.sql", "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c LIMIT 2500000) "
                                      "SELECT count(*) FROM c;")  # runs to the work bound: about a second under the window
        limit, processes, stop = resource.getrlimit(resource.RLIMIT_AS), [], threading.Event()
        seen = {"engine_changed": 0, "windows": 0, "allocated": None, "child_limit": None}
        spawn = detectors._LoaderConnection._spawn

        def recorded():
            processes.append(spawn())
            return processes[-1]

        def watch():  # the reviewer's thread_window2.py, acting while the loader's window is open
            while not stop.is_set():
                if resource.getrlimit(resource.RLIMIT_AS) != limit:
                    seen["engine_changed"] += 1
                try:
                    text = pathlib.Path(f"/proc/{processes[0].pid}/limits").read_text(encoding="ascii") if processes else ""
                except OSError:
                    text = ""
                row = next((line.split()[3:5] for line in text.splitlines() if line.startswith("Max address space")), None)
                if row and row[0] != row[1]:  # soft below hard: a statement is running under its window
                    seen["windows"] += 1
                    if seen["allocated"] is None:
                        block = bytearray(200 << 20)  # failed in 24 of 24 tries while the window was the engine's
                        seen["allocated"] = len(block) >> 20
                        del block
                        done = subprocess.run([sys.executable, "-I", "-c", "import resource; print(list(resource.getrlimit("
                                               "resource.RLIMIT_AS)))"], capture_output=True, text=True, timeout=60)
                        seen["child_limit"] = json.loads(done.stdout)
                stop.wait(0.001)

        watcher = threading.Thread(target=watch)
        with mock.patch.object(detectors._LoaderConnection, "_spawn", staticmethod(recorded)):
            watcher.start()
            try:
                conn, problems = detectors.schema_memory(self.base, [name])
                conn.close()
            finally:
                stop.set()
                watcher.join()
        self.assertEqual([(p["kind"], p["refused"]) for p in problems], [("unsafe-schema-sql", ["work limit"])])
        self.assertGreater(seen["windows"], 0, seen)  # the window was open, in the loader
        self.assertEqual((seen["engine_changed"], seen["allocated"], seen["child_limit"]), (0, 200, list(limit)), seen)


class Connection(_Base):
    def test_rows_errors_and_cursors_behave_as_sqlite3(self):
        conn, problems = detectors.schema_memory(FIXTURE, ["schema.sql"])
        try:
            self.assertEqual(problems, [])
            self.assertEqual(conn.execute("SELECT x'00ff', 1.5, NULL, 'é', 7").fetchall(), [(b"\x00\xff", 1.5, None, "é", 7)])
            self.assertEqual(conn.execute("SELECT :a, :b", {"a": b"\x01", "b": 2}).fetchone(), (b"\x01", 2))
            rows = conn.execute("WITH RECURSIVE c(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM c WHERE i < 1000) SELECT i FROM c")
            self.assertEqual(rows.description[0][0], "i")
            self.assertEqual(rows.fetchmany(3), [(1,), (2,), (3,)])
            self.assertEqual(sum(row[0] for row in rows), sum(range(4, 1001)))  # iteration continues where it was
            stale = conn.execute("SELECT 1 UNION ALL SELECT 2")
            self.assertEqual(conn.execute("SELECT 3").fetchone(), (3,))
            with self.assertRaises(detectors.sqlite3.ProgrammingError):  # one cursor at a time: a new execute closed it
                stale.fetchall()
            for sql, error, name in (("SELECT * FROM nope", detectors.sqlite3.OperationalError, "SQLITE_ERROR"),
                                     ("PRAGMA main.page_size", detectors.sqlite3.DatabaseError, "SQLITE_AUTH")):
                with self.subTest(sql), self.assertRaises(error) as caught:
                    conn.execute(sql).fetchall()
                self.assertEqual(getattr(caught.exception, "sqlite_errorname", None), name)
            with self.assertRaises(detectors.sqlite3.ProgrammingError):
                conn.execute("SELECT ?", (1, 2))
            with self.assertRaises(UnicodeEncodeError):  # as sqlite3 itself raises for a str it cannot encode
                conn.execute("SELECT '\ud800'")
            self.assertEqual(conn.execute("CREATE INDEX probe ON tasks (title)").fetchall(), [])
        finally:
            conn.close()
        if detectors._process_memory()[1] is not None:
            self.assertIsInstance(conn.peak_growth_kib, int)  # the loader's own measured peak
        with self.assertRaises(detectors.sqlite3.ProgrammingError):
            conn.execute("SELECT 1")
        conn.close()  # idempotent


class SplitterBounds(_Base):
    def test_sqlite_statement_boundaries_keep_strings_comments_and_triggers(self):
        table = "/* create; table */ CREATE TABLE t(x);"
        trigger = "\n-- the trigger; next\nCREATE TRIGGER t_change AFTER INSERT ON t BEGIN UPDATE t SET x = x || ';'; END;"
        insert = "\nINSERT INTO t VALUES ('one;two')"
        script = table + trigger + insert
        deadline = float("inf")
        self.assertEqual(list(detectors._sql_statements(script, deadline)), [table, trigger, insert + ";"])
        self.assertEqual(list(detectors._sql_statements("; -- ;\n/* ; */ \n", deadline)), [])
        self.assertEqual(list(detectors._sql_statements("/* unclosed", deadline)), ["/* unclosed;"])
        conn, problems = detectors.schema_memory(self.base, [self.write("schema.sql", script)])
        try:
            self.assertEqual(problems, [])
            self.assertEqual(conn.execute("SELECT x FROM t").fetchall(), [("one;two;",)])
        finally:
            conn.close()

    def test_split_scan_budget_refuses_only_the_script_that_exceeds_it(self):
        names = [self.write("first.sql", "CREATE TABLE first(x);"),
                 self.write("bounded.sql", "SELECT 'a;b;c;d;e;f';"),
                 self.write("last.sql", "CREATE TABLE last(x);")]
        with mock.patch.object(detectors, "SQL_SPLIT_SCAN_LIMIT", 32):
            conn, problems = detectors.schema_memory(self.base, names)
        try:
            self.assertEqual([(p["path"], p["kind"], p["refused"]) for p in problems],
                             [("bounded.sql", "unsafe-schema-sql", ["work limit"])])
            self.assertEqual(conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY 1").fetchall(),
                             [("first",), ("last",)])
        finally:
            conn.close()

    def test_parsing_uses_the_same_deadline_as_the_loader(self):
        conn = detectors._LoaderConnection()
        clock = [10.0]
        complete = detectors.sqlite3.complete_statement

        def charge_split_time(statement):
            clock[0] += 0.25
            return complete(statement)

        try:
            with (mock.patch.object(detectors.time, "monotonic", side_effect=lambda: clock[0]),
                  mock.patch.object(detectors.sqlite3, "complete_statement", side_effect=charge_split_time),
                  mock.patch.object(conn, "_call", return_value={}) as call):
                self.assertIsNone(conn._script("schema.sql", "SELECT 1", budget=1.0))
                request, timeout = call.call_args.args
                self.assertEqual(request["bounds"]["time"], 0.75)
                self.assertEqual(timeout, 0.75 + detectors.SQL_LOADER_MARGIN_S)
                call.reset_mock()
                problem = conn._script("schema.sql", "SELECT 1", budget=0.1)
                self.assertEqual((problem["kind"], problem["refused"]), ("unsafe-schema-sql", ["time limit"]))
                call.assert_not_called()
        finally:
            conn.close()


class QueryBatchBounds(_Base):
    def test_database_query_checks_share_one_deadline_and_report_skipped_work(self):
        name = self.write("schema.sql", "CREATE TABLE t(x);")
        conn, problems = detectors.schema_memory(self.base, [name])
        self.assertEqual(problems, [])
        self.addCleanup(conn.close)
        clock = [10.0]
        requests = []
        real_call = conn._call

        def call(message, timeout=None):
            if message["op"] != "execute":
                return real_call(message, timeout)
            requests.append((message["bounds"]["time"], timeout))
            try:
                return real_call(message, timeout)
            finally:
                clock[0] += 0.75

        queries = [("queries.py", 1, "SELECT x FROM t"), ("queries.py", 2, "SELECT missing FROM t"),
                   ("queries.py", 3, "SELECT later FROM t")]
        with (mock.patch.object(detectors, "schema_memory", return_value=(conn, [])),
              mock.patch.object(detectors, "SQL_SCRIPTS_TIME_S", 1.0),
              mock.patch.object(detectors.time, "monotonic", side_effect=lambda: clock[0]),
              mock.patch.object(conn, "_call", side_effect=call)):
            report = detectors.detect_database(self.base, [name], extra_queries=queries)
        margin = detectors.SQL_LOADER_MARGIN_S
        self.assertEqual(requests, [(1.0, 1.0 + margin), (0.25, 0.25 + margin)])
        self.assertEqual((report["status"], report["queries"], report["queries_checked"]), ("partial", 3, 2))
        self.assertIn("shared time bound (1 s)", report["reason"])
        self.assertEqual([(row["kind"], row["location"]["line"]) for row in report["findings"]], [("query-error", 2)])

    def test_completed_database_query_checks_keep_the_report_shape(self):
        name = self.write("schema.sql", "CREATE TABLE t(x);")
        report = detectors.detect_database(self.base, [name], extra_queries=[("queries.py", 1, "SELECT x FROM t")])
        self.assertEqual((report["status"], report["reason"], report["queries"], report["findings"]), ("ran", None, 1, []))
        self.assertNotIn("queries_checked", report)

    def test_final_query_that_reaches_the_shared_bound_is_reported_partial(self):
        name = self.write("schema.sql", "CREATE TABLE t(x);")
        query = ("queries.py", 1, "SELECT x FROM t")
        for watchdog in (True, False):
            with self.subTest(watchdog=watchdog):
                conn, problems = detectors.schema_memory(self.base, [name])
                self.assertEqual(problems, [])
                self.addCleanup(conn.close)
                real_call = conn._call

                def call(message, timeout=None):
                    if message["op"] != "execute":
                        return real_call(message, timeout)
                    if watchdog:
                        raise detectors._LoaderStopped("time limit", "fixture timeout")
                    return {"error": {"class": "OperationalError", "message": "fixture timeout",
                                      "errorname": "SQLITE_INTERRUPT", "errorcode": 9},
                            "refused": ["time limit"]}

                with (mock.patch.object(detectors, "schema_memory", return_value=(conn, [])),
                      mock.patch.object(detectors, "SQL_SCRIPTS_TIME_S", 1.0),
                      mock.patch.object(conn, "_call", side_effect=call)):
                    with self.assertRaisesRegex(detectors.sqlite3.OperationalError, "fixture timeout"):
                        conn.execute(query[2])  # the public cursor API keeps its SQLite exception
                    report = detectors.detect_database(self.base, [name], extra_queries=[query])
                self.assertEqual((report["status"], report["queries"], report["queries_checked"]), ("partial", 1, 0))
                self.assertIn("shared time bound (1 s)", report["reason"])
                self.assertEqual(report["findings"], [])



# --------------------------------------------------------------------------- re-check 4 (recheck-upgrade-4 resources)
SLOW = "WITH RECURSIVE c(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM c LIMIT 1000000000000) SELECT count(*) FROM c;"


class TimeIsBoundedPerStatement(_Base):
    """R1: the 5 s per-script bound was checked only by the progress handler, which SQLite calls once a statement has run
    100 instructions: 30 short statements of a 0.5 s LIKE each, or one 82-byte LIKE (one opcode), ran to the engine's
    60 s backstop with no refusal, and k schema files held the read-only audit for about k x 60 s."""

    def test_an_expired_script_is_refused_before_sqlite_executes_it(self):
        name = self.write("expired.sql", "CREATE TABLE a(x);")
        with mock.patch.object(detectors, "SQL_TIME_LIMIT_S", -1.0):
            conn, problems = detectors.schema_memory(self.base, [name])
        try:
            self.assertEqual([(p["path"], p["kind"], p["refused"]) for p in problems],
                             [(name, "unsafe-schema-sql", ["time limit"])])
            self.assertIn("schema statement splitting reached its time limit", problems[0]["error"])
            self.assertIsNone(conn.stopped)
            self.assertEqual(conn.execute("SELECT name FROM sqlite_master").fetchall(), [])
        finally:
            conn.close()

    def test_a_script_of_short_statements_stops_at_its_time_bound(self):
        name = self.write("short.sql", "CREATE TABLE a(x); CREATE TABLE b(x); CREATE TABLE c(x);")
        # Dispatch under a positive budget. Expire it only after the first real SQLite statement.
        self.assertEqual(detectors.SCHEMA_LOADER.count(SCRIPT_LINE), 1)
        loader = detectors.SCHEMA_LOADER.replace(SCRIPT_LINE, SCRIPT_LINE + '                    state["deadline"] = 0.0\n')
        compile(loader, "<schema-loader fixture>", "exec")
        with mock.patch.object(detectors, "SQL_PROGRESS_STEP", 10 ** 9), mock.patch.object(detectors, "SCHEMA_LOADER", loader):
            conn, problems = detectors.schema_memory(self.base, [name])  # the progress handler never runs here
        try:
            self.assertEqual([(p["kind"], p["refused"]) for p in problems], [("unsafe-schema-sql", ["time limit"])])
            self.assertIsNone(conn.stopped)
            self.assertEqual(conn.execute("SELECT name FROM sqlite_master").fetchall(), [("a",)])  # stopped after one
        finally:
            conn.close()
        with mock.patch.object(detectors, "SQL_PROGRESS_STEP", 10 ** 9), mock.patch.object(detectors, "SQL_WORK_LIMIT", -1):
            conn, problems = detectors.schema_memory(self.base, [name])
        conn.close()
        self.assertEqual([(p["kind"], p["refused"]) for p in problems], [("unsafe-schema-sql", ["work limit"])])
        conn, problems = detectors.schema_memory(self.base, [name])
        conn.close()
        self.assertEqual(problems, [])

    def test_a_callers_short_statement_past_its_time_bound_is_interrupted(self):
        conn, problems = detectors.schema_memory(FIXTURE, ["schema.sql"])
        try:
            self.assertEqual(problems, [])
            with mock.patch.object(detectors, "SQL_PROGRESS_STEP", 10 ** 9), mock.patch.object(detectors, "SQL_TIME_LIMIT_S", -1.0), \
                    self.assertRaises(detectors.sqlite3.OperationalError) as caught:
                conn.execute("SELECT 1")
            self.assertIn("time limit", str(caught.exception))
            self.assertEqual(conn.execute("SELECT 1").fetchone(), (1,))  # a refusal of one statement, not of the loader
        finally:
            conn.close()

    def test_a_like_pattern_past_its_bound_is_refused_and_ordinary_patterns_work(self):
        wide = self.write("like.sql", "SELECT printf('%.*c', 999000, 'a') LIKE '%' || printf('%.*c', 30000, 'a') || 'b';")
        glob = self.write("glob.sql", "SELECT printf('%.*c', 999000, 'a') GLOB '*' || printf('%.*c', 49990, 'a') || 'b';")
        conn, problems = detectors.schema_memory(self.base, [wide, glob])  # 29 s and 74 s, one opcode each, before
        conn.close()
        self.assertEqual([(p["path"], p["kind"], p["refused"]) for p in problems],
                         [("like.sql", "unsafe-schema-sql", ["size limit"]), ("glob.sql", "unsafe-schema-sql", ["size limit"])])
        self.assertIn("pattern too complex", problems[0]["error"])
        name = self.write("ok.sql", "CREATE TABLE t(x CHECK (x LIKE '%' || 'a' || '%')); INSERT INTO t VALUES ('cat');"
                                    "SELECT 'abc' GLOB '*b*';")
        conn, problems = detectors.schema_memory(self.base, [name])
        try:
            self.assertEqual((problems, conn.execute(f"SELECT 'x' LIKE '{'_' * 999}'").fetchone()), ([], (0,)))
        finally:
            conn.close()

    def test_a_statement_that_gives_no_answer_is_stopped_at_its_own_bound(self):
        with mock.patch.object(detectors, "SCHEMA_LOADER", hostile_loader()), mock.patch.object(detectors, "SQL_LOADER_TIMEOUT_S", 3600.0), \
                mock.patch.object(detectors, "SQL_TIME_LIMIT_S", 1.0), mock.patch.object(detectors, "SQL_LOADER_MARGIN_S", 1.0):
            conn, problems = detectors.schema_memory(FIXTURE, ["schema.sql"])
            try:
                self.assertEqual(problems, [])
                with self.assertRaises(detectors.sqlite3.OperationalError) as caught:  # one long opcode, made deterministic
                    conn.execute(f"SELECT '{HANG}'")
                self.assertIn("no answer within 2 s", str(caught.exception))
            finally:
                conn.close()

    def test_all_scripts_of_one_call_share_one_time_budget(self):
        names = [self.write(f"{tag}.sql", f"CREATE TABLE {tag}(x); {SLOW}") for tag in ("a", "b", "c", "d")]
        with mock.patch.object(detectors, "SQL_WORK_LIMIT", 10 ** 15), mock.patch.object(detectors, "SQL_TIME_LIMIT_S", 0.6), \
                mock.patch.object(detectors, "SQL_SCRIPTS_TIME_S", 1.0):
            conn, problems = detectors.schema_memory(self.base, names)  # each script runs until its time bound
        conn.close()
        self.assertEqual([(p["path"], p["refused"]) for p in problems], [(name, ["time limit"]) for name in names])
        self.assertIn("together reached their time bound (1 s)", problems[-1]["error"])  # the budget, not 4 x 0.6 s
        self.assertIn("not loaded", problems[-1]["error"])

    def test_the_read_only_audit_with_a_slow_like_in_the_schema_ends_audited(self):
        target = self.base / "target"
        shutil.copytree(FIXTURE, target)
        (target / "slow.sql").write_text("SELECT printf('%.*c', 999000, 'a') LIKE '%' || printf('%.*c', 30000, 'a') || 'b';\n",
                                         encoding="utf-8")
        manifest = json.loads((target / "gaie-upgrade.json").read_text(encoding="utf-8"))
        manifest["schema"] = [*manifest["schema"], "slow.sql"]
        (target / "gaie-upgrade.json").write_text(json.dumps(manifest), encoding="utf-8")
        (self.base / "home").mkdir(mode=0o700)
        done = subprocess.run([sys.executable, "-I", "-c", AUDIT, str(self.base), str(ROOT), str(CAP_MIB + 512)],
                              capture_output=True, text=True, timeout=600)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        result = json.loads(done.stdout)  # 116 s for two such files before, problems [] in both loads
        self.assertEqual((result["status"], result["paths"], result["refused"]), ("audited", ["slow.sql"], ["size limit"]))


if __name__ == "__main__":
    unittest.main()
