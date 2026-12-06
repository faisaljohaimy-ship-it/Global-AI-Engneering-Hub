# F1 persistent runtime

Status: implemented in `engineering_os/runtime.py`, tested by `tests/test_runtime.py`.
Not deployed: no always-on host is provisioned (see "What is not proven").

The runtime keeps work alive independently of any chat session: tasks are stored in
a database, workers are separate processes, and a supervisor keeps them running.

## Parts

| Part | What it does |
|---|---|
| Persistent queue | Tasks in SQLite (WAL, `synchronous=FULL`) in a private 0700 directory outside Git. |
| Idempotent enqueue | The same task id and body is one task; a changed body under a used id is refused. Ids of the generated form `t<digits>` are reserved. |
| Lease and fencing token | A worker leases a task for a TTL. Each lease has a higher token; `checkpoint`, `complete` and `fail` with an old token are refused. |
| Heartbeat and run limit | A worker extends its lease while the handler runs, up to the task's `max_run` (default one hour). Past it the lease is lost, the worker process exits and the supervisor replaces it. The heartbeat shows the process is alive, not that the handler is progressing; `max_run` is the bound on a hung handler. |
| Watchdog (`reap`) | Requeues a task whose lease expired, keeping its checkpoint, and forgets silent workers. Run by the supervisor, it also marks dead a queued task whose kind has no registered handler. |
| Checkpoint recovery | A handler saves progress with `ctx.save`; the next attempt receives it. |
| Retry and dead letter | A failed task retries with exponential backoff; after `max_attempts` it is `dead` and keeps its error. A task that keeps killing its worker also ends `dead`. |
| Circuit breaker | Per task kind: opens after consecutive handler failures, cools down, admits one probe, and closes only when that probe succeeds. Tasks leased before it opened finish without moving it. A lost lease does not count as a failure (a host crash loses them all at once); a task that keeps killing its worker is bounded by `max_attempts`. |
| Named locks | `acquire`/`release` with a TTL and a fencing token that is never issued twice for a name, including after a release. |
| Supervisor | Restarts dead workers with backoff, runs the watchdog, records its own heartbeat. Workers exit after their current task when their supervisor is gone. |
| Failover | A second supervisor on the same state directory waits and takes over when the first one's lock expires (3 intervals, at least 3 s). A supervisor that finds it lost the lock stops its workers. Between the takeover and that check both pools can run; fencing keeps task state correct meanwhile. |
| Status | `status [--json] [--watch N]`: version, SHA, uptime, availability, workers, task counts, latency p50/p95, recovery count and MTTR, breakers. |

## Guarantees and limits

- Execution is at-least-once; completion is exactly-once. A handler that acts outside
  the runtime database must use `ctx.key` as its own idempotency key.
- Locks, leases and failover assume one clock and one database file: one host, or
  processes sharing one local filesystem. They give no protection across a network
  partition between hosts.
- The runtime calls no model and no provider and opens no socket. Its status reports
  cost as not measured for that reason.
- A value that was not measured is reported as absent, never estimated.
- Times are wall-clock. A clock step moves lease deadlines and can distort a duration.
- Recovery time (MTTR) runs from the lost lease's last heartbeat to the next lease of
  that task, so it includes detection, queueing and any breaker cooldown.
- An outage is a gap in supervisor heartbeats longer than 3 intervals and at least 3 s.

## Commands

```sh
python3 -m engineering_os.runtime --state-dir DIR supervise --workers 2
python3 -m engineering_os.runtime --state-dir DIR enqueue KIND --payload JSON [--id ID]
python3 -m engineering_os.runtime --state-dir DIR status [--json] [--watch SECONDS]
python3 -m engineering_os.runtime --state-dir DIR worker --handlers package.module:HANDLERS
```

Built-in task kinds: `noop` and `layers.status` (reads layer receipts from the
directory its payload names; runs no test). Other kinds come from `--handlers`,
which imports the module the operator names.

## What the tests prove

`tests/test_runtime.py` uses real processes and `SIGKILL`:

- a killed worker's task resumes from its checkpoint on another worker, with every
  step written exactly once;
- the supervisor restarts killed workers;
- after the supervisor is killed its surviving workers exit on their own, and a new
  supervisor finishes every task with no step lost or repeated, with the outage measured;
- a handler that hangs past `max_run` loses its task, and a task of an unknown kind
  is marked dead;
- a standby supervisor takes over after the active one is killed;
- Arabic and English payloads round-trip through the command line.

## What is not proven

- The restart backoff and the demotion of a stalled supervisor have no test.
- The test workload's exactly-once check holds for one writer at a time; it is not a
  proof for a foreign side effect under a stale worker.
- No 48-hour run, host reboot or network outage has been run on a deployed host.
  `deploy/f1-runtime/README.md` gives the procedure that produces that evidence.
- The runtime is not bound to a layer in `governance/layers.json`, and no engine or
  agent submits work to it yet.
