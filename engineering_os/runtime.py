#!/usr/bin/env python3
"""F1 persistent runtime: a durable task queue with a supervisor, on one host.

Standard library only. State is one SQLite database (WAL, synchronous=FULL) in a
private directory outside Git. What it guarantees and what it does not:

* A task is stored before ``enqueue`` returns and is never dropped. It ends as
  ``done`` or ``dead``, and a dead task keeps its last error. It is dead when its
  attempts are exhausted, or when the supervisor's watchdog finds it queued under
  a kind no handler is registered for. A handler that runs past the task's
  ``max_run`` loses its lease and the attempt counts as failed.
* ``enqueue`` is idempotent on the task id: the same id and body is one task.
* Execution is at-least-once. Completion is exactly-once: every lease carries a
  fencing token, and ``checkpoint``/``complete``/``fail`` of a stale token are
  refused. A handler that acts outside this database must use ``ctx.key`` as its
  own idempotency key; this module cannot make a foreign side effect atomic.
* A worker that dies loses its lease when the lease expires; the watchdog
  (``reap``) requeues the task with its last checkpoint.
* Times are wall-clock (``time.time``): a clock step moves every lease deadline
  and can produce a wrong duration in the status.
* Locks and leases rely on one shared clock and one shared database file. That
  is one host, or several processes over one local filesystem. It is not a
  consensus protocol and gives no protection across a network partition.

Nothing here calls a model or a provider, spends money or opens a socket.
"""
import argparse
import importlib
import json
import os
import pathlib
import re
import secrets
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCHEMA_VERSION = 1
STATES = ("queued", "leased", "done", "dead")
AUTO_ID = re.compile(r"t\d+\Z")
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL,
  max_run REAL NOT NULL DEFAULT 3600, not_before REAL NOT NULL, lease_owner TEXT, lease_token INTEGER NOT NULL DEFAULT 0,
  lease_expires REAL, lease_beat REAL, leased_at REAL, lost_at REAL,
  checkpoint TEXT, result TEXT, error TEXT,
  created REAL NOT NULL, first_leased REAL, finished REAL);
CREATE INDEX IF NOT EXISTS tasks_ready ON tasks(state, not_before, created);
CREATE TABLE IF NOT EXISTS workers(
  id TEXT PRIMARY KEY, pid INTEGER NOT NULL, started REAL NOT NULL,
  heartbeat REAL NOT NULL, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS breakers(
  kind TEXT PRIMARY KEY, failures INTEGER NOT NULL, state TEXT NOT NULL,
  opened_at REAL, probe TEXT);
CREATE TABLE IF NOT EXISTS locks(
  name TEXT PRIMARY KEY, owner TEXT NOT NULL, token INTEGER NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS events(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, type TEXT NOT NULL,
  task TEXT, worker TEXT, detail TEXT);
"""


class RuntimeError_(Exception):
    """A refused runtime operation."""


class LeaseLost(RuntimeError_):
    """The caller no longer holds the lease it names."""


def _inside_git(path):
    return any((parent / ".git").exists() for parent in (path, *path.parents))


def safe_state_dir(path, create=True):
    """Return a private state directory: owned by this user, mode 0700, outside Git."""
    given = pathlib.Path(path).absolute()
    path = given.resolve()
    if given.is_symlink() or _inside_git(path):
        raise RuntimeError_("state directory must be outside a Git checkout and not a symlink")
    if not path.exists():
        if not create:
            raise RuntimeError_("state directory does not exist: " + str(path))
        path.mkdir(mode=0o700, parents=True)
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise RuntimeError_("state directory must be a user-owned directory with mode 0700")
    return path


def grace(interval):
    """Seconds without a supervisor heartbeat before it counts as down; also its lock TTL."""
    return max(3 * interval, 3.0)


def percentile(values, fraction):
    """Nearest-rank percentile of measured values; None when there are none."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, int(-(-fraction * len(ordered) // 1)) - 1))]


class Runtime:
    """The durable store. Every public method is one committed transaction."""

    def __init__(self, state_dir, clock=time.time, breaker_threshold=3, breaker_cooldown=30.0, create=True):
        self.dir = safe_state_dir(state_dir, create)
        if not create and not (self.dir / "runtime.db").exists():
            raise RuntimeError_("no runtime database in " + str(self.dir))
        self.clock = clock
        self.breaker_threshold = breaker_threshold
        self.breaker_cooldown = breaker_cooldown
        self.db = sqlite3.connect(self.dir / "runtime.db", timeout=30, isolation_level=None,
                                  check_same_thread=False)
        os.chmod(self.dir / "runtime.db", 0o600)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self._guard = threading.RLock()
        self.db.executescript(SCHEMA)  # idempotent; commits on its own
        with self._tx() as now:
            self.db.execute("INSERT OR IGNORE INTO meta VALUES('schema', ?)", (str(SCHEMA_VERSION),))
            self.db.execute("INSERT OR IGNORE INTO meta VALUES('created', ?)", (repr(now),))
        if self.meta("schema") != str(SCHEMA_VERSION):
            raise RuntimeError_("unsupported runtime schema " + str(self.meta("schema")))

    def close(self):
        self.db.close()

    class _Tx:
        def __init__(self, runtime):
            self.runtime = runtime

        def __enter__(self):
            self.runtime._guard.acquire()
            try:
                self.runtime.db.execute("BEGIN IMMEDIATE")
            except BaseException:
                self.runtime._guard.release()
                raise
            return self.runtime.clock()

        def __exit__(self, kind, value, trace):
            try:
                self.runtime.db.execute("ROLLBACK" if kind else "COMMIT")
            finally:
                self.runtime._guard.release()
            return False

    def _tx(self):
        return self._Tx(self)

    def _event(self, now, type_, task=None, worker=None, **detail):
        self.db.execute("INSERT INTO events(at, type, task, worker, detail) VALUES(?,?,?,?,?)",
                        (now, type_, task, worker, json.dumps(detail, sort_keys=True) if detail else None))

    def meta(self, key, default=None):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def _set_meta(self, key, value):
        self.db.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, str(value)))

    # -- queue -------------------------------------------------------------
    def enqueue(self, kind, payload=None, task_id=None, max_attempts=5, delay=0.0, max_run=3600.0):
        """Store a task. The same id with the same kind and payload is one task."""
        if not isinstance(kind, str) or not kind or len(kind) > 80:
            raise RuntimeError_("kind must be a short non-empty string")
        if not 1 <= int(max_attempts) <= 100:
            raise RuntimeError_("max_attempts must be between 1 and 100")
        if not 0 < float(max_run) <= 7 * 86400:
            raise RuntimeError_("max_run must be positive and at most seven days")
        if task_id is not None and (not isinstance(task_id, str) or not task_id or len(task_id) > 200
                                    or AUTO_ID.match(task_id)):
            raise RuntimeError_("a task id is a non-empty string that is not of the generated form t<digits>")
        body = json.dumps(payload, sort_keys=True, allow_nan=False)
        with self._tx() as now:
            if task_id is None:
                seq = int(self.meta("next_id", "1"))
                self._set_meta("next_id", seq + 1)
                task_id = "t%08d" % seq
            row = self.db.execute("SELECT kind, payload FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row:
                if (row["kind"], row["payload"]) != (kind, body):
                    raise RuntimeError_("task id already used with a different body: " + task_id)
                return {"id": task_id, "created": False}
            self.db.execute(
                "INSERT INTO tasks(id, kind, payload, state, max_attempts, max_run, not_before, created)"
                " VALUES(?,?,?,'queued',?,?,?,?)",
                (task_id, kind, body, int(max_attempts), float(max_run), now + delay, now))
            self._event(now, "enqueued", task_id, kind=kind)
            return {"id": task_id, "created": True}

    def _breaker_allows(self, kind, now):
        row = self.db.execute("SELECT * FROM breakers WHERE kind=?", (kind,)).fetchone()
        if not row or row["state"] == "closed":
            return True
        if row["state"] == "open":
            return now - row["opened_at"] >= self.breaker_cooldown
        return row["probe"] is None

    def lease(self, worker, kinds=None, ttl=30.0):
        """Lease the oldest ready task this worker may run, or return None."""
        with self._tx() as now:
            # Scan candidates lazily and without their bodies: a large backlog is not loaded
            # to lease one task. Kinds that cannot be leased now are filtered in SQL.
            blocked = [r["kind"] for r in self.db.execute("SELECT kind FROM breakers").fetchall()
                       if not self._breaker_allows(r["kind"], now)]
            wanted = sorted(kinds) if kinds is not None else None
            sql = "SELECT id FROM tasks WHERE state='queued' AND not_before<=?"
            args = [now]
            if wanted is not None:
                sql += " AND kind IN (%s)" % ",".join("?" * len(wanted))
                args += wanted
            if blocked:
                sql += " AND kind NOT IN (%s)" % ",".join("?" * len(blocked))
                args += blocked
            chosen = self.db.execute(sql + " ORDER BY created, id LIMIT 1", args).fetchone()
            rows = [] if chosen is None else [
                self.db.execute("SELECT * FROM tasks WHERE id=?", (chosen["id"],)).fetchone()]
            for row in rows:
                kind = row["kind"]
                breaker = self.db.execute("SELECT state FROM breakers WHERE kind=?", (kind,)).fetchone()
                if breaker and breaker["state"] != "closed":
                    self.db.execute("UPDATE breakers SET state='half_open', probe=? WHERE kind=?",
                                    (row["id"], kind))
                    self._event(now, "breaker_half_open", row["id"], worker, kind=kind)
                token = row["lease_token"] + 1
                self.db.execute(
                    "UPDATE tasks SET state='leased', attempts=attempts+1, lease_owner=?, lease_token=?,"
                    " lease_expires=?, lease_beat=?, leased_at=?, lost_at=NULL,"
                    " first_leased=COALESCE(first_leased, ?) WHERE id=?",
                    (worker, token, now + min(ttl, row["max_run"]), now, now, now, row["id"]))
                if row["lost_at"] is not None:
                    self._event(now, "resumed", row["id"], worker, downtime=now - row["lost_at"])
                return {"id": row["id"], "kind": kind, "payload": json.loads(row["payload"]),
                        "token": token, "attempt": row["attempts"] + 1,
                        "checkpoint": json.loads(row["checkpoint"]) if row["checkpoint"] else None}
        return None

    def _held(self, task_id, worker, token):
        return "state='leased' AND id=? AND lease_owner=? AND lease_token=?", (task_id, worker, token)

    def _in_time(self, task_id, worker, token, now):
        """Raise LeaseLost when the attempt is past its run deadline, whatever the watchdog has seen."""
        where, args = self._held(task_id, worker, token)
        if not self.db.execute("SELECT 1 FROM tasks WHERE " + where + " AND ? < leased_at + max_run",
                               (*args, now)).fetchone():
            raise LeaseLost("the lease is no longer held or the attempt ran past max_run")

    def _require(self, cursor):
        if cursor.rowcount != 1:
            raise LeaseLost("the lease is no longer held")

    def heartbeat(self, task_id, worker, token, ttl=30.0):
        where, args = self._held(task_id, worker, token)
        with self._tx() as now:
            self._require(self.db.execute(
                "UPDATE tasks SET lease_expires=MIN(?, leased_at + max_run), lease_beat=? WHERE " + where
                + " AND ? < leased_at + max_run", (now + ttl, now, *args, now)))

    def checkpoint(self, task_id, worker, token, data):
        where, args = self._held(task_id, worker, token)
        body = json.dumps(data, sort_keys=True, allow_nan=False)
        with self._tx() as now:
            self._in_time(task_id, worker, token, now)
            self._require(self.db.execute("UPDATE tasks SET checkpoint=? WHERE " + where, (body, *args)))

    def complete(self, task_id, worker, token, result=None):
        where, args = self._held(task_id, worker, token)
        with self._tx() as now:
            kind = self.db.execute("SELECT kind FROM tasks WHERE id=?", (task_id,)).fetchone()
            if not kind:
                raise LeaseLost("unknown task")
            self._in_time(task_id, worker, token, now)
            self._require(self.db.execute(
                "UPDATE tasks SET state='done', result=?, error=NULL, finished=?, lease_owner=NULL,"
                " lease_expires=NULL WHERE " + where,
                (json.dumps(result, sort_keys=True, allow_nan=False), now, *args)))
            # a success closes the breaker only when it is closed already or this task was its probe
            self.db.execute("DELETE FROM breakers WHERE kind=? AND (state='closed' OR probe=?)",
                            (kind["kind"], task_id))
            self._event(now, "done", task_id, worker)

    def _trip(self, kind, now, task_id):
        row = self.db.execute("SELECT * FROM breakers WHERE kind=?", (kind,)).fetchone()
        if row and row["state"] != "closed" and row["probe"] != task_id:
            return  # a task leased before the breaker opened does not move an open breaker
        failures = (row["failures"] if row else 0) + 1
        opened = failures >= self.breaker_threshold or bool(row and row["state"] == "half_open")
        self.db.execute(
            "INSERT INTO breakers VALUES(?,?,?,?,NULL) ON CONFLICT(kind) DO UPDATE SET"
            " failures=excluded.failures, state=excluded.state, opened_at=excluded.opened_at, probe=NULL",
            (kind, failures, "open" if opened else "closed", now if opened else None))
        if opened:
            self._event(now, "breaker_open", task_id, kind=kind, failures=failures)

    def fail(self, task_id, worker, token, error, backoff=1.0):
        """Record a handler failure: retry with exponential backoff, or mark the task dead."""
        where, args = self._held(task_id, worker, token)
        with self._tx() as now:
            row = self.db.execute("SELECT kind, attempts, max_attempts FROM tasks WHERE id=?",
                                  (task_id,)).fetchone()
            if not row:
                raise LeaseLost("unknown task")
            dead = row["attempts"] >= row["max_attempts"]
            self._require(self.db.execute(
                "UPDATE tasks SET state=?, error=?, not_before=?, finished=?, lease_owner=NULL,"
                " lease_expires=NULL WHERE " + where,
                ("dead" if dead else "queued", str(error)[:2000],
                 now + min(backoff * 2 ** (row["attempts"] - 1), 300.0), now if dead else None, *args)))
            self._trip(row["kind"], now, task_id)
            self._event(now, "dead" if dead else "retry", task_id, worker, error=str(error)[:200])

    def reap(self, worker_ttl=15.0, known_kinds=None):
        """Watchdog: requeue tasks whose lease expired and forget silent workers.

        With ``known_kinds`` a queued task of any other kind is marked dead, so a
        mistyped kind does not wait forever.
        """
        recovered = []
        with self._tx() as now:
            if known_kinds is not None:
                for row in self.db.execute("SELECT id, kind FROM tasks WHERE state='queued'").fetchall():
                    if row["kind"] not in known_kinds:
                        self.db.execute("UPDATE tasks SET state='dead', error=?, finished=? WHERE id=?",
                                        ("no handler is registered for kind " + row["kind"], now, row["id"]))
                        self._event(now, "dead", row["id"], error="unknown kind")
            for row in self.db.execute(
                    "SELECT * FROM tasks WHERE state='leased' AND lease_expires<=?", (now,)).fetchall():
                dead = row["attempts"] >= row["max_attempts"]
                self.db.execute(
                    "UPDATE tasks SET state=?, lease_owner=NULL, lease_expires=NULL, not_before=?,"
                    " lost_at=?, error=?, finished=? WHERE id=?",
                    ("dead" if dead else "queued", now, None if dead else row["lease_beat"],
                     "lease expired on " + str(row["lease_owner"]), now if dead else None, row["id"]))
                # Only a lost probe moves the breaker. A crash of the host loses every lease at
                # once and must not open every breaker; a task that kills its worker is bounded
                # by max_attempts instead.
                self.db.execute("UPDATE breakers SET state='open', opened_at=?, probe=NULL WHERE probe=?",
                                (now, row["id"]))
                self._event(now, "dead" if dead else "recovered", row["id"], row["lease_owner"],
                            lost_at=row["lease_beat"])
                recovered.append(row["id"])
            lost = self.db.execute("DELETE FROM workers WHERE state='alive' AND heartbeat<=?",
                                   (now - worker_ttl,)).rowcount
            self.db.execute("DELETE FROM workers WHERE state<>'alive'")
            if lost:
                self._event(now, "workers_lost", count=lost)
        return recovered

    # -- workers and locks ---------------------------------------------------
    def worker_beat(self, worker, pid=None, state="alive"):
        with self._tx() as now:
            self.db.execute(
                "INSERT INTO workers VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET"
                " heartbeat=excluded.heartbeat, state=excluded.state, pid=excluded.pid",
                (worker, pid or os.getpid(), now, now, state))

    def acquire(self, name, owner, ttl=30.0):
        """Take or renew a named lock. Returns its fencing token, or None when held elsewhere."""
        with self._tx() as now:
            row = self.db.execute("SELECT * FROM locks WHERE name=?", (name,)).fetchone()
            held = bool(row) and row["expires"] > now
            if held and row["owner"] != owner:
                return None
            # the row is kept after a release, so a token is never issued twice
            token = row["token"] + (not held) if row else 1
            self.db.execute(
                "INSERT INTO locks VALUES(?,?,?,?) ON CONFLICT(name) DO UPDATE SET owner=excluded.owner,"
                " token=excluded.token, expires=excluded.expires", (name, owner, token, now + ttl))
            return token

    def release(self, name, owner):
        with self._tx():
            return self.db.execute("UPDATE locks SET owner='', expires=0 WHERE name=? AND owner=? AND owner<>''",
                                   (name, owner)).rowcount == 1

    # -- supervisor bookkeeping and measurements -------------------------------
    def supervisor_beat(self, owner, interval):
        """Record a supervisor heartbeat; a gap longer than ``grace(interval)`` is an outage."""
        with self._tx() as now:
            last = self.meta("supervisor_beat")
            if self.meta("first_start") is None:
                self._set_meta("first_start", repr(now))
            if last is None or self.meta("supervisor_owner") != owner or now - float(last) > grace(interval):
                if last is not None and now - float(last) > grace(interval):
                    self._event(now, "outage", worker=owner, seconds=now - float(last))
                self._set_meta("up_since", repr(now))
                self._set_meta("supervisor_owner", owner)
                self._event(now, "supervisor_up", worker=owner)
            self._set_meta("supervisor_beat", repr(now))
            self._set_meta("supervisor_interval", repr(interval))

    def task(self, task_id):
        row = self.db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            return None
        item = dict(row)
        for key in ("payload", "checkpoint", "result"):
            item[key] = json.loads(item[key]) if item[key] else None
        return item

    def events(self, kind=None):
        rows = self.db.execute("SELECT * FROM events" + (" WHERE type=?" if kind else "") + " ORDER BY seq",
                               (kind,) if kind else ()).fetchall()
        return [{**dict(row), "detail": json.loads(row["detail"]) if row["detail"] else {}} for row in rows]

    def status(self):
        """Measured state only. A value this runtime has not measured is None, never an estimate."""
        with self._tx() as now:
            counts = {state: 0 for state in STATES}
            for row in self.db.execute("SELECT state, COUNT(*) AS n FROM tasks GROUP BY state"):
                counts[row["state"]] = row["n"]
            done = self.db.execute(
                "SELECT created, first_leased, leased_at, finished FROM tasks WHERE state='done'"
                " ORDER BY finished DESC LIMIT 2000").fetchall()
            wait = [row["first_leased"] - row["created"] for row in done]
            run = [row["finished"] - row["leased_at"] for row in done]
            total = [row["finished"] - row["created"] for row in done]
            downtimes = [event["detail"]["downtime"] for event in self.events("resumed")]
            outages = [event["detail"]["seconds"] for event in self.events("outage")]
            beat, interval = self.meta("supervisor_beat"), float(self.meta("supervisor_interval", "0") or 0)
            up = beat is not None and now - float(beat) <= grace(interval)
            first = self.meta("first_start")
            span = now - float(first) if first else 0.0
            down = sum(outages) + (now - float(beat) if beat is not None and not up else 0.0)
            workers = self.db.execute("SELECT COUNT(*) AS n FROM workers WHERE state='alive'").fetchone()["n"]
            breakers = self.db.execute("SELECT kind, state, failures FROM breakers").fetchall()

            def spread(values):
                return {"samples": len(values), "p50": percentile(values, 0.5), "p95": percentile(values, 0.95)}

            return {
                "schema_version": SCHEMA_VERSION, "measured_at": now,
                "supervisor": {"running": up, "owner": self.meta("supervisor_owner"),
                               "uptime_seconds": (now - float(self.meta("up_since")) if up else 0.0)
                               if first else None,
                               "observed_seconds": span if first else None,
                               "outage_seconds": down if first else None, "outages": len(outages),
                               "availability": (span - down) / span if span > 0 else None},
                "workers": {"alive": workers},
                "tasks": counts,
                "latency_seconds": {"queue_wait": spread(wait), "run": spread(run), "total": spread(total)},
                # recovery time runs from the lost lease's last heartbeat to the next lease of the task
                "recovery": {"recovered": len(self.events("recovered")), "resumed": len(downtimes),
                             "mttr_seconds": sum(downtimes) / len(downtimes) if downtimes else None,
                             "max_seconds": max(downtimes) if downtimes else None},
                "breakers": [dict(row) for row in breakers],
                "cost": {"measured": False, "reason": "this runtime calls no model or paid provider"},
            }


# -- handlers -----------------------------------------------------------------
class Context:
    """What a handler receives. ``key`` is stable across retries of the same task."""

    def __init__(self, runtime, lease, worker):
        self._runtime, self._lease, self._worker = runtime, lease, worker
        self.key, self.kind, self.payload = lease["id"], lease["kind"], lease["payload"]
        self.attempt, self.checkpoint = lease["attempt"], lease["checkpoint"]

    def save(self, data):
        self._runtime.checkpoint(self.key, self._worker, self._lease["token"], data)
        self.checkpoint = data


def _noop(ctx):
    return {"ok": True}


def _layers_status(ctx):
    """Read-only layer receipt status from a private state directory. Runs no test."""
    from engineering_os import layers
    rows = layers.status(None, state_dir=(ctx.payload or {}).get("state"))
    return {"layers": {row["id"]: row["status"] for row in rows}}


HANDLERS = {"noop": _noop, "layers.status": _layers_status}


def load_handlers(spec):
    """Merge ``module:NAME`` (a dict of kind to callable) into the built-in handlers."""
    handlers = dict(HANDLERS)
    if spec:
        module, _, name = spec.partition(":")
        extra = getattr(importlib.import_module(module), name or "HANDLERS")
        if not isinstance(extra, dict) or not all(callable(value) for value in extra.values()):
            raise RuntimeError_("handlers must be a dict of kind to callable")
        handlers.update(extra)
    return handlers


class _Stop:
    def __init__(self):
        self.flag = threading.Event()
        for number in (signal.SIGTERM, signal.SIGINT):
            try:
                signal.signal(number, lambda *_: self.flag.set())
            except ValueError:
                pass


def run_worker(state_dir, worker, handlers=None, ttl=30.0, poll=0.5, max_tasks=None, idle_exit=None,
               stop=None, parent=None, exit_on_lost=False):
    """Lease and run tasks until stopped. Returns the number of tasks this call finished.

    With ``parent`` (a supervisor's pid) the worker stops after its current task once
    that process is no longer its parent, so a dead supervisor leaves no orphan pool.
    With ``exit_on_lost`` the process exits when a running handler loses its lease
    (it ran past ``max_run`` or stopped heartbeating), so a hung handler does not
    occupy a worker slot forever; the supervisor starts a replacement.
    """
    runtime, handlers, stop = Runtime(state_dir), handlers or HANDLERS, stop or _Stop().flag
    finished, idle_since = 0, time.monotonic()
    try:
        while not stop.is_set() and (max_tasks is None or finished < max_tasks):
            if parent is not None and os.getppid() != parent:
                break
            runtime.worker_beat(worker)
            lease = runtime.lease(worker, set(handlers), ttl)
            if lease is None:
                if idle_exit is not None and time.monotonic() - idle_since >= idle_exit:
                    break
                stop.wait(poll)
                continue
            beating = threading.Event()

            def beat(lease=lease):
                while not beating.wait(ttl / 3):
                    try:
                        runtime.heartbeat(lease["id"], worker, lease["token"], ttl)
                        runtime.worker_beat(worker)
                    except LeaseLost:
                        if exit_on_lost and not beating.is_set():
                            os._exit(70)
                        return
                    except sqlite3.Error:
                        continue  # a busy database is retried at the next beat

            thread = threading.Thread(target=beat, daemon=True)
            thread.start()
            try:
                result = handlers[lease["kind"]](Context(runtime, lease, worker))
                beating.set()  # the handler is done: a lost lease no longer means a hung handler
                runtime.complete(lease["id"], worker, lease["token"], result)
            except LeaseLost:
                pass
            except Exception as error:  # a handler failure is data, not a worker crash
                try:
                    runtime.fail(lease["id"], worker, lease["token"], "%s: %s" % (type(error).__name__, error))
                except LeaseLost:
                    pass
            finally:
                beating.set()
                thread.join()
            finished, idle_since = finished + 1, time.monotonic()
    finally:
        runtime.worker_beat(worker, state="stopped")
        runtime.close()
    return finished


def restart_delay(restarts):
    """Seconds before a worker slot is restarted: 0.5 s doubling to a 30 s cap, for any count."""
    return min(2.0 ** min(restarts, 10) * 0.25, 30.0)


def _stop_children(slots):
    for slot in slots:
        if slot["proc"] is not None and slot["proc"].poll() is None:
            slot["proc"].terminate()
    for slot in slots:
        if slot["proc"] is not None:
            try:
                slot["proc"].wait(timeout=10)
            except subprocess.TimeoutExpired:
                slot["proc"].kill()
                slot["proc"].wait()
            slot["proc"] = None


def supervise(state_dir, workers=2, interval=1.0, ttl=30.0, handlers_spec=None, max_seconds=None,
              owner=None, stop=None, python=sys.executable):
    """Keep ``workers`` worker processes alive, run the watchdog, and hold the supervisor lock.

    A second supervisor on the same state directory waits in standby and takes over
    when the first one's lock expires (failover on one host or one shared filesystem).
    """
    runtime, stop = Runtime(state_dir), stop or _Stop().flag
    owner = owner or "supervisor-%s-%d-%s" % (socket.gethostname(), os.getpid(), secrets.token_hex(4))
    kinds = set(load_handlers(handlers_spec))
    slots = [{"proc": None, "restarts": 0, "started": 0.0, "next": 0.0} for _ in range(workers)]
    began, active = time.monotonic(), False
    command = [python, "-s", "-B", "-m", "engineering_os.runtime", "--state-dir", str(runtime.dir), "worker",
               "--ttl", str(ttl), "--parent", str(os.getpid())] + (["--handlers", handlers_spec] if handlers_spec else [])
    try:
        while not stop.is_set() and (max_seconds is None or time.monotonic() - began < max_seconds):
            if runtime.acquire("supervisor", owner, ttl=grace(interval)) is None:
                if active:  # demoted after a stall: the new supervisor has its own pool
                    _stop_children(slots)
                active = False
                stop.wait(interval)
                continue
            active = True
            runtime.supervisor_beat(owner, interval)
            runtime.reap(worker_ttl=max(ttl, grace(interval)), known_kinds=kinds)
            for index, slot in enumerate(slots):
                proc, now = slot["proc"], time.monotonic()
                if proc is not None and proc.poll() is None:
                    if now - slot["started"] > 60:
                        slot["restarts"] = 0
                    continue
                if proc is not None:
                    with runtime._tx() as at:
                        runtime._event(at, "worker_exit", worker=slot["id"], code=proc.returncode)
                    slot["proc"], slot["restarts"] = None, slot["restarts"] + 1
                    slot["next"] = now + restart_delay(slot["restarts"])
                if now < slot["next"]:
                    continue
                slot["id"] = "%s-w%d-%d" % (owner, index, slot["restarts"])
                slot["proc"] = subprocess.Popen(command + ["--id", slot["id"]], cwd=ROOT, stdin=subprocess.DEVNULL)
                slot["started"] = now
            stop.wait(interval)
    finally:
        _stop_children(slots)
        if active:
            runtime.release("supervisor", owner)
        runtime.close()


def render(status, source):
    """A text dashboard of the measured status and the source it was measured on."""
    sup, lat, rec = status["supervisor"], status["latency_seconds"], status["recovery"]

    def show(value, unit="s"):
        return "not measured" if value is None else ("%.3f%s" % (value, unit) if isinstance(value, float) else str(value))

    lines = [
        "F1 runtime   version %s   sha %s" % (source["version"], source["sha"] or "unknown"),
        "supervisor   %s   uptime %s   availability %s over %s" % (
            "RUNNING" if sup["running"] else "DOWN", show(sup["uptime_seconds"]),
            show(sup["availability"] * 100.0 if sup["availability"] is not None else None, "%"),
            show(sup["observed_seconds"])),
        "workers      alive=%d" % status["workers"]["alive"],
        "tasks        " + ", ".join("%s=%d" % (state, status["tasks"][state]) for state in STATES),
        "latency      total p50 %s p95 %s (%d samples); run p50 %s p95 %s" % (
            show(lat["total"]["p50"]), show(lat["total"]["p95"]), lat["total"]["samples"],
            show(lat["run"]["p50"]), show(lat["run"]["p95"])),
        "recovery     recovered %d, resumed %d, MTTR %s, worst %s" % (
            rec["recovered"], rec["resumed"], show(rec["mttr_seconds"]), show(rec["max_seconds"])),
        "breakers     " + (", ".join("%s:%s" % (row["kind"], row["state"]) for row in status["breakers"]) or "all closed"),
        "cost         not measured: " + status["cost"]["reason"],
    ]
    return "\n".join(lines)


def source_identity():
    version = (ROOT / "engineering_os" / "VERSION").read_text().strip()
    try:
        sha = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True,
                             timeout=10, check=False).stdout.strip() or None
    except OSError:
        sha = None
    return {"version": version, "sha": sha}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--state-dir", required=True, help="private directory outside Git, mode 0700")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("enqueue")
    add.add_argument("kind")
    add.add_argument("--payload", default="null", help="JSON")
    add.add_argument("--id")
    add.add_argument("--max-attempts", type=int, default=5)
    add.add_argument("--max-run", type=float, default=3600.0, help="seconds one attempt may hold its lease")
    work = commands.add_parser("worker")
    work.add_argument("--id")
    work.add_argument("--ttl", type=float, default=30.0)
    work.add_argument("--handlers")
    work.add_argument("--max-tasks", type=int)
    work.add_argument("--idle-exit", type=float)
    work.add_argument("--parent", type=int, help="exit when this pid is no longer the parent")
    run = commands.add_parser("supervise")
    run.add_argument("--workers", type=int, default=2)
    run.add_argument("--interval", type=float, default=1.0)
    run.add_argument("--ttl", type=float, default=30.0)
    run.add_argument("--handlers")
    run.add_argument("--max-seconds", type=float)
    show = commands.add_parser("status")
    show.add_argument("--json", action="store_true")
    show.add_argument("--watch", type=float, help="redraw every N seconds")
    commands.add_parser("reap")
    args = parser.parse_args(argv)
    try:
        if args.command == "worker":
            run_worker(args.state_dir, args.id or "worker-%d" % os.getpid(), load_handlers(args.handlers),
                       ttl=args.ttl, max_tasks=args.max_tasks, idle_exit=args.idle_exit, parent=args.parent,
                       exit_on_lost=True)
            return 0
        if args.command == "supervise":
            supervise(args.state_dir, args.workers, args.interval, args.ttl, args.handlers, args.max_seconds)
            return 0
        runtime = Runtime(args.state_dir, create=args.command == "enqueue")
        if args.command == "enqueue":
            print(json.dumps(runtime.enqueue(args.kind, json.loads(args.payload), args.id, args.max_attempts,
                                             max_run=args.max_run)))
        elif args.command == "reap":
            print(json.dumps({"recovered": runtime.reap()}))
        else:
            while True:
                status = runtime.status()
                print(json.dumps({**status, "source": source_identity()}, sort_keys=True) if args.json
                      else render(status, source_identity()), flush=True)
                if not args.watch:
                    break
                time.sleep(args.watch)
        return 0
    except (RuntimeError_, ValueError) as error:
        print(json.dumps({"status": "error", "error": str(error)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
