#!/usr/bin/env python3
"""F1 0.2.3 bounded sampler. Sampling is never host acceptance or proof of uptime.

Run as the runtime's service user. This helper enqueues synthetic offline noops,
calls upstream status (which opens a writable SQLite transaction), and reads only
its own probe counts. It never injects faults or changes networking.
"""
import argparse
import contextlib
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import uuid

PIN = "c3055ab0234bc19c8510acffc8cf71811538ecfc"
PINS = {
    "engineering_os/runtime.py": "94f112eda0ec4549c6f5a87e81c441d6ad749d848fb5611a451a537b4d06a5c9",
    "engineering_os/__init__.py": "3b480d69dd6d595e5929668d3daa3aece10ae92700bc58e65b800660b01c9d66",
    "engineering_os/VERSION": "3ab94c04d24986f3af288ba1cda2c0bbddbc5a89dff097182805f54578e1ea75",
}
STOP = threading.Event()


def canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=True, allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(canonical(data)).hexdigest()


def no_links(path):
    path = Path(path).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("symlink paths are refused")
    return path


def private_dir(path, create=False):
    path = no_links(path)
    if any((p / ".git").exists() for p in (path, *path.parents)):
        raise ValueError("state/evidence must be outside Git")
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("state/evidence must be an owned 0700 directory")
    return path


def safe_file(path):
    no_links(path)
    if path.exists():
        info = path.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise ValueError("evidence file must be an owned 0600 single-link regular file")


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_json(path, data):
    safe_file(path)
    tmp = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(canonical(data) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        sync_dir(path.parent)
    finally:
        if tmp.exists():
            tmp.unlink()


def read_json(path):
    safe_file(path)
    return json.loads(path.read_text())


def verify_source(source):
    source = Path(source).absolute()
    for name, expected in PINS.items():
        file = source / name
        no_links(file)
        if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != expected:
            raise ValueError("pinned source mismatch: " + name)
    return source


def clock_point():
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        boot = None
    return {"wall": time.time(), "monotonic": time.monotonic(), "boot_id": boot}


def advance_clock(previous, current, interval):
    wall = current["wall"] - previous["wall"]
    same_boot = bool(current["boot_id"]) and current["boot_id"] == previous["boot_id"]
    mono = current["monotonic"] - previous["monotonic"]
    flags = []
    if same_boot and mono >= 0:
        elapsed = mono
        if abs(wall - mono) > 5:
            flags.append("wall_clock_step")
    else:
        elapsed = max(0, wall)
        flags.append("reboot_or_unknown_boot_clock_gap")
        if wall < 0:
            flags.append("backward_clock_across_boot")
    if elapsed > interval * 2.5 + 5:
        flags.append("sampling_gap")
    return elapsed, flags


def validate_config(scope, hours, interval, duration, drain):
    if any(not math.isfinite(x) or x <= 0 for x in (hours, interval, drain)):
        raise ValueError("hours, interval and drain must be finite positive numbers")
    if interval > 300:
        raise ValueError("sampling interval must be at most 300 seconds")
    if scope == "host" and (hours < 48 or duration is not None):
        raise ValueError("host scope requires at least 48 hours; no duration override")
    target = duration if duration is not None else hours * 3600
    if not math.isfinite(target) or target <= 0:
        raise ValueError("duration must be finite and positive")
    return float(target)


def initialize(folder, source, state_dir, scope, hours, interval, duration=None, drain=120):
    target = validate_config(scope, hours, interval, duration, drain)
    config = {"source": str(source), "state_dir": str(state_dir), "scope": scope,
              "target_seconds": target, "interval_seconds": interval, "drain_seconds": drain}
    file = folder / "run.json"
    if file.exists():
        run = read_json(file)
        if run["config"] != config or run["source_commit"] != PIN:
            raise ValueError("resume configuration differs; use a new evidence directory")
        return run
    run = {"schema_version": 1, "run_id": uuid.uuid4().hex, "source_commit": PIN,
           "runtime_version": "0.2.3", "pins": PINS, "config": config,
           "start_clock": clock_point(), "acceptance": "NOT_EVALUATED"}
    write_json(file, run)
    return run


def records(folder, run, repair=False):
    file = folder / "samples.jsonl"
    if not file.exists():
        return [], False
    safe_file(file)
    raw = file.read_bytes()
    cut = raw.rfind(b"\n") + 1
    partial = raw[cut:]
    if partial and repair:
        tail = folder / ("interrupted-tail-" + uuid.uuid4().hex + ".bin")
        fd = os.open(tail, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(partial)
            stream.flush()
            os.fsync(stream.fileno())
        with open(file, "r+b") as stream:
            stream.truncate(cut)
            stream.flush()
            os.fsync(stream.fileno())
        sync_dir(folder)
    rows, previous = [], digest(run)
    for line in raw[:cut].splitlines():
        row = json.loads(line)
        recorded_hash = row.pop("record_hash")
        if row["sequence"] != len(rows) or row["previous_hash"] != previous or digest(row) != recorded_hash:
            raise ValueError("sample ledger sequence/hash mismatch")
        row["record_hash"] = recorded_hash
        rows.append(row)
        previous = recorded_hash
    return rows, bool(partial) or any(folder.glob("interrupted-tail-*.bin"))


def append_record(folder, run, rows, record):
    record["sequence"] = len(rows)
    record["previous_hash"] = rows[-1]["record_hash"] if rows else digest(run)
    record["record_hash"] = digest(record)
    file = folder / "samples.jsonl"
    safe_file(file)
    fd = os.open(file, os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "ab") as stream:
        stream.write(canonical(record) + b"\n")
        stream.flush()
        os.fsync(stream.fileno())
    sync_dir(folder)
    rows.append(record)
    write_json(folder / "checkpoint.json", {"next_sequence": len(rows), "pending": False})


def upstream(source, state_dir, *arguments):
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
    cmd = [sys.executable, "-E", "-s", "-B", "-m", "engineering_os.runtime", "--state-dir", str(state_dir), *arguments]
    result = subprocess.run(cmd, cwd=source, env=env, text=True, capture_output=True,
                            stdin=subprocess.DEVNULL, timeout=40, check=False)
    if result.returncode:
        raise RuntimeError("upstream command failed: " + arguments[0] + "; exit=" + str(result.returncode))
    return json.loads(result.stdout)


def probe_id(run, sequence):
    return "f1soak-" + run["run_id"] + "-" + str(sequence).zfill(8)


def probe_counts(state_dir, run):
    file = state_dir / "runtime.db"
    no_links(file)
    if not file.is_file():
        raise ValueError("runtime database missing")
    with contextlib.closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        rows = db.execute("SELECT state, COUNT(*) FROM tasks WHERE id GLOB ? GROUP BY state",
                          ("f1soak-" + run["run_id"] + "-*",)).fetchall()
    counts = {name: 0 for name in ("queued", "leased", "done", "dead")}
    counts.update(dict(rows))
    return counts


def sample(folder, run, rows, source, state_dir, enqueue=True):
    sequence = len(rows)
    checkpoint = folder / "checkpoint.json"
    if checkpoint.exists():
        saved = read_json(checkpoint)
        if saved.get("pending") and saved.get("next_sequence") == sequence:
            enqueue = saved["enqueue"]
    write_json(checkpoint, {"next_sequence": sequence, "pending": True, "enqueue": enqueue})
    previous = rows[-1]["clock"] if rows else run["start_clock"]
    current = clock_point()
    elapsed, flags = advance_clock(previous, current, run["config"]["interval_seconds"])
    row = {"clock": current, "elapsed_seconds": (rows[-1]["elapsed_seconds"] if rows else 0) + elapsed,
           "clock_flags": flags, "probe_id": probe_id(run, sequence) if enqueue else None, "errors": []}
    try:
        verify_source(source)
        row["pinned_source_valid"] = True
    except (OSError, ValueError) as error:
        row["pinned_source_valid"] = False
        row["errors"].append(type(error).__name__ + ": " + str(error))
        append_record(folder, run, rows, row)
        return row
    if enqueue:
        try:
            payload = json.dumps({"synthetic": True, "run_id": run["run_id"], "sequence": sequence})
            row["enqueue"] = upstream(source, state_dir, "enqueue", "noop", "--id", row["probe_id"],
                                      "--payload", payload, "--max-run", "60")
        except Exception as error:
            row["errors"].append(type(error).__name__ + ": " + str(error))
    try:
        row["status"] = upstream(source, state_dir, "status", "--json")
        row["probe_counts"] = probe_counts(state_dir, run)
    except Exception as error:
        row["errors"].append(type(error).__name__ + ": " + str(error))
    append_record(folder, run, rows, row)
    return row


def make_report(run, rows, partial=False):
    latest = rows[-1] if rows else {}
    elapsed = latest.get("elapsed_seconds", 0)
    complete = elapsed >= run["config"]["target_seconds"]
    probes = latest.get("probe_counts", {})
    expected = sum(bool(row.get("probe_id")) for row in rows)
    errors = [error for row in rows for error in row.get("errors", [])]
    clocks = [{"sequence": row["sequence"], "flags": row["clock_flags"]} for row in rows if row["clock_flags"]]
    down = sum(row.get("status", {}).get("supervisor", {}).get("running") is False for row in rows)
    lost = max(0, expected - sum(probes.values()))
    pending = probes.get("queued", 0) + probes.get("leased", 0)
    faults = bool(errors or partial or lost or probes.get("dead", 0) or (complete and pending))
    scope = run["config"]["scope"]
    state = ("LOCAL_SMOKE_COMPLETE" if scope == "local-smoke" else "SAMPLING_COMPLETE_PENDING_DRILLS") if complete else "IN_PROGRESS"
    if complete and faults:
        state = "SAMPLING_COMPLETE_WITH_FAILURES"
    return {"schema_version": 1, "run_id": run["run_id"], "scope": scope, "source_commit": PIN,
            "sampler_status": state, "host_acceptance": "NOT_EVALUATED", "external_execution_proven": False,
            "48h_duration_accounted": scope == "host" and complete and elapsed >= 172800,
            "48h_sampling_complete": scope == "host" and complete and elapsed >= 172800 and not faults and not clocks,
            "elapsed_accounted_seconds": elapsed, "target_seconds": run["config"]["target_seconds"],
            "sample_count": len(rows), "expected_probes": expected, "probe_counts": probes,
            "missing_probes": lost, "pending_probes": pending, "errors": errors,
            "supervisor_down_samples": down, "clock_and_gap_findings": clocks,
            "interrupted_partial_record": partial,
            "required_independent_evidence": ["worker kill/replacement", "supervisor crash/restart", "host reboot/boot ID",
                                              "offline continuity during controlled network loss", "verified backup restoration"],
            "boundary": "Heartbeat samples are not continuous uptime. Reboot gaps use wall time and require clock review. No fault drills or deployment are performed by this sampler."}


def save_report(folder, run, rows, partial=False):
    report = make_report(run, rows, partial)
    write_json(folder / "report.json", report)
    return report


def run_sampler(args):
    source = verify_source(args.source)
    state = private_dir(args.state_dir)
    folder = private_dir(args.evidence_dir, create=True)
    lock = folder / "sampler.lock"
    safe_file(lock)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a+") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run = initialize(folder, source, state, args.scope, args.hours, args.interval, args.duration_seconds, args.drain_seconds)
        rows, partial = records(folder, run, repair=True)
        if (folder / "finished.json").exists():
            receipt = read_json(folder / "finished.json")
            if not rows or receipt["run_id"] != run["run_id"] or receipt["last_hash"] != rows[-1]["record_hash"]:
                raise ValueError("finalization receipt does not match sample ledger")
            report = make_report(run, rows, partial)
            print(json.dumps(report, indent=2))
            return 2 if report["sampler_status"] == "SAMPLING_COMPLETE_WITH_FAILURES" else 0
        target, interval = run["config"]["target_seconds"], run["config"]["interval_seconds"]
        while not STOP.is_set():
            previous = rows[-1]["clock"] if rows else run["start_clock"]
            delta, _ = advance_clock(previous, clock_point(), interval)
            elapsed = (rows[-1]["elapsed_seconds"] if rows else 0) + delta
            final = elapsed >= target
            sample(folder, run, rows, source, state, enqueue=not final)
            report = save_report(folder, run, rows, partial)
            if not rows[-1].get("pinned_source_valid"):
                raise ValueError("source changed during run; no further commands executed")
            if final:
                break
            STOP.wait(min(interval, max(0.01, target - rows[-1]["elapsed_seconds"])))
        if not STOP.is_set():
            deadline = time.monotonic() + args.drain_seconds
            while report["pending_probes"] and time.monotonic() < deadline and not STOP.is_set():
                STOP.wait(min(2, max(0, deadline - time.monotonic())))
                sample(folder, run, rows, source, state, enqueue=False)
                report = save_report(folder, run, rows, partial)
        report = save_report(folder, run, rows, partial)
        if not STOP.is_set():
            write_json(folder / "finished.json", {"run_id": run["run_id"], "last_hash": rows[-1]["record_hash"],
                                                  "finalized_wall": time.time()})
        print(json.dumps(report, indent=2))
        return 130 if STOP.is_set() else (2 if report["sampler_status"] == "SAMPLING_COMPLETE_WITH_FAILURES" else 0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--source", required=True)
    run.add_argument("--state-dir", required=True)
    run.add_argument("--evidence-dir", required=True)
    run.add_argument("--scope", choices=("host", "local-smoke"), default="host")
    run.add_argument("--hours", type=float, default=48)
    run.add_argument("--interval", type=float, default=60)
    run.add_argument("--duration-seconds", type=float)
    run.add_argument("--drain-seconds", type=float, default=120)
    summary = commands.add_parser("summarize")
    summary.add_argument("--evidence-dir", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            for number in (signal.SIGTERM, signal.SIGINT):
                signal.signal(number, lambda *_: STOP.set())
            return run_sampler(args)
        folder = private_dir(args.evidence_dir)
        run = read_json(folder / "run.json")
        rows, partial = records(folder, run)
        report = make_report(run, rows, partial)
        print(json.dumps(report, indent=2))
        print("\n%s; %.1fs / %.1fs; host acceptance: NOT_EVALUATED" %
              (report["sampler_status"], report["elapsed_accounted_seconds"], report["target_seconds"]), file=sys.stderr)
        return 0
    except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error) as error:
        print("soak: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
