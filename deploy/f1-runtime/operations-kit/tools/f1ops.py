#!/usr/bin/env python3
"""Private, stdlib-only operations helper for pinned F1 runtime 0.2.3.

The runtime is never patched. Snapshot calls its existing CLI; backup uses the
SQLite online backup API; restore only creates a new directory. No server,
provider, credential lookup, network request or external deployment is included.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time

RELEASE = "0.2.3"
PIN = "c3055ab0234bc19c8510acffc8cf71811538ecfc"
PINNED_FILES = {
    "engineering_os/runtime.py": "94f112eda0ec4549c6f5a87e81c441d6ad749d848fb5611a451a537b4d06a5c9",
    "engineering_os/__init__.py": "3b480d69dd6d595e5929668d3daa3aece10ae92700bc58e65b800660b01c9d66",
    "engineering_os/VERSION": "3ab94c04d24986f3af288ba1cda2c0bbddbc5a89dff097182805f54578e1ea75",
}
REQUIRED_TABLES = {"meta", "tasks", "workers", "breakers", "locks", "events"}
STATES = ("queued", "leased", "done", "dead")
SCHEDULED_NAME = re.compile(r"scheduled-\d{8}T\d{12}Z-[0-9a-f]{8}\Z")
SCHEDULED_LOCK = ".f1ops-scheduled.lock"


class Refused(ValueError):
    """The operation could not meet its safety or evidence contract."""


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def no_links(path: Path) -> Path:
    """Reject symlinks in every existing component, including broken ones."""
    absolute = Path(os.path.abspath(path))
    for part in (absolute, *absolute.parents):
        if part.is_symlink():
            raise Refused("symlink paths are refused")
    return absolute


def regular_file(path: Path, *, owned: bool = False) -> Path:
    path = no_links(path)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise Refused("expected a single-link regular file")
    if owned and info.st_uid != os.getuid():
        raise Refused("file is not owned by the current user")
    return path


def private_dir(path: Path, *, new: bool = False) -> Path:
    path = no_links(path)
    if any((parent / ".git").exists() for parent in (path, *path.parents)):
        raise Refused("private state must remain outside Git")
    if new:
        if path.exists():
            raise Refused("destination already exists; choose a new directory")
        if not path.parent.is_dir():
            raise Refused("destination parent must already exist")
        path.mkdir(mode=0o700)
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise Refused("directory must be owned by the current user with mode 0700")
    return path


def atomic_private_write(path: Path, value: str | bytes) -> None:
    path = no_links(path)
    if not path.parent.is_dir():
        raise Refused("output parent must already exist")
    if path.exists():
        regular_file(path, owned=True)
    payload = value.encode("utf-8") if isinstance(value, str) else value
    descriptor, temporary = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    temporary = Path(temporary)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if temporary.exists():
            temporary.unlink()


def write_json(path: Path, value: dict) -> None:
    atomic_private_write(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n")


def read_json(path: Path) -> dict:
    path = regular_file(path)
    if path.stat().st_size > 8 * 1024 * 1024:
        raise Refused("JSON exceeds the 8 MiB operations limit")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise Refused("invalid JSON") from error
    if not isinstance(value, dict):
        raise Refused("JSON object required")
    return value


def command_env() -> dict:
    # Ignore inherited Python and Git injection/config variables. Do not read keys.
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("PYTHON", "GIT_"))}
    env.update({"PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
                "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_OPTIONAL_LOCKS": "0"})
    return env


def verify_source(source: Path) -> dict:
    source = source.absolute().resolve(strict=True)
    for relative, expected in PINNED_FILES.items():
        if sha256(regular_file(source / relative)) != expected:
            raise Refused("source file differs from the 0.2.3 pin: " + relative)
    # The three hashes bind the code used by status, not the complete repository.
    # Root-owned checkouts may be refused by Git for the f1 service user.
    result = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
                             "-C", str(source), "rev-parse", "HEAD"],
                            capture_output=True, text=True, timeout=10, env=command_env())
    git_sha = result.stdout.strip() if result.returncode == 0 else None
    if git_sha is not None and git_sha != PIN:
        raise Refused("observed checkout HEAD differs from the release pin")
    return {"expected_commit": PIN, "version": RELEASE, "observed_git_sha": git_sha,
            "core_hashes_verified": True, "verified_files": PINNED_FILES,
            "identity_note": "Core files are hash-verified. A null Git SHA is unknown, not a verified full checkout."}


def snapshot(source: Path, state_dir: Path, output: Path) -> dict:
    identity = verify_source(source)
    state = private_dir(state_dir)
    regular_file(state / "runtime.db", owned=True)
    result = subprocess.run([sys.executable, "-s", "-B", "-m", "engineering_os.runtime",
                             "--state-dir", str(state), "status", "--json"],
                            cwd=source.absolute().resolve(), env=command_env(),
                            capture_output=True, text=True, timeout=40)
    if result.returncode != 0:
        # No raw stderr is copied: operational data may eventually be sensitive.
        raise Refused("upstream status command failed (exit %d)" % result.returncode)
    try:
        runtime = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise Refused("upstream status did not return JSON") from error
    if not isinstance(runtime, dict) or runtime.get("schema_version") != 1:
        raise Refused("unrecognized runtime status schema")
    if runtime.get("source", {}).get("version") != RELEASE:
        raise Refused("runtime status version differs from pin")
    recorded = {"format": "f1-ops-snapshot-v1", "captured_at_utc": utc_now(),
                "source_verification": identity, "runtime": runtime,
                "scope": "single-host runtime observation; external deployment is not assessed",
                "notes": ["Status is an observation, not proof of 48-hour continuity.",
                          "Upstream status opens the existing SQLite store and may update its internal metadata.",
                          "Worker count is upstream bookkeeping, not an independent live-process census.",
                          "Model/API usage and hosting cost are not measured."]}
    write_json(output, recorded)
    return recorded


def open_readonly(path: Path) -> sqlite3.Connection:
    regular_file(path, owned=True)
    db = sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=10)
    db.execute("PRAGMA query_only=ON")
    return db


def inspect_database(path: Path) -> dict:
    with contextlib.closing(open_readonly(path)) as db:
        integrity = [row[0] for row in db.execute("PRAGMA integrity_check")]
        if integrity != ["ok"]:
            raise Refused("database integrity check failed")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not REQUIRED_TABLES.issubset(tables):
            raise Refused("required runtime tables are missing")
        schema = db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        if schema != ("1",):
            raise Refused("unsupported runtime schema")
        counts = {state: 0 for state in STATES}
        for state, count in db.execute("SELECT state,COUNT(*) FROM tasks GROUP BY state"):
            if state not in counts:
                raise Refused("unknown task state in database")
            counts[state] = count
        return {"runtime_schema": 1, "integrity": "ok", "tasks": counts}


def backup(state_dir: Path, output: Path, source: Path | None = None) -> dict:
    state = private_dir(state_dir)
    source_db = regular_file(state / "runtime.db", owned=True)
    for suffix in ("-wal", "-shm"):
        side = state / ("runtime.db" + suffix)
        if side.exists() or side.is_symlink():
            regular_file(side, owned=True)
    identity = verify_source(source) if source is not None else None
    # The output is new and private before SQLite creates any bytes in it.
    destination = private_dir(output, new=True)
    target = destination / "runtime.db"
    started = time.monotonic()
    try:
        descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        origin = open_readonly(source_db)
        copied = sqlite3.connect(target)
        try:
            def progress(status, remaining, total):
                if time.monotonic() - started > 60:
                    raise Refused("online backup exceeded its 60-second time budget")
            origin.backup(copied, pages=256, progress=progress, sleep=0.05)
            copied.execute("PRAGMA journal_mode=DELETE")
            copied.execute("PRAGMA synchronous=FULL")
        finally:
            copied.close()
            origin.close()
        with target.open("rb") as stream:
            os.fsync(stream.fileno())
        inspection = inspect_database(target)
        manifest = {"format": "f1-sqlite-backup-v1", "created_at_utc": utc_now(),
                    "method": "sqlite3.Connection.backup; consistent committed database snapshot",
                    "expected_runtime_version": RELEASE,
                    "observed_runtime_version": identity["version"] if identity else None,
                    "source_verification": identity, **inspection,
                    "database": {"name": "runtime.db", "bytes": target.stat().st_size,
                                 "sha256": sha256(target)},
                    "privacy": "Contains complete task/checkpoint/result data. Keep private; do not publish.",
                    "recovery_limit": "Restoring a past snapshot loses changes after capture; external effects may replay."}
        write_json(destination / "manifest.json", manifest)
        return manifest
    except BaseException:
        # Only the directory exclusively created above is removed after failure.
        shutil.rmtree(destination)
        raise


def verify_backup(directory: Path) -> dict:
    directory = private_dir(directory)
    manifest = read_json(directory / "manifest.json")
    if manifest.get("format") != "f1-sqlite-backup-v1":
        raise Refused("unrecognized backup manifest")
    item = manifest.get("database")
    if not isinstance(item, dict) or item.get("name") != "runtime.db":
        raise Refused("backup must refer to runtime.db only")
    path = regular_file(directory / "runtime.db", owned=True)
    if set(p.name for p in directory.iterdir()) != {"runtime.db", "manifest.json"}:
        raise Refused("backup directory has unexpected files; no archive extraction is supported")
    if path.stat().st_size != item.get("bytes") or sha256(path) != item.get("sha256"):
        raise Refused("backup database hash or size mismatch")
    inspected = inspect_database(path)
    if inspected["runtime_schema"] != manifest.get("runtime_schema") or inspected["tasks"] != manifest.get("tasks"):
        raise Refused("backup contents disagree with manifest")
    return manifest


def restore(backup_dir: Path, destination: Path) -> dict:
    manifest = verify_backup(backup_dir)
    target_dir = private_dir(destination, new=True)
    try:
        source_db = regular_file(backup_dir / "runtime.db", owned=True)
        # Open exclusively so no existing state can be replaced.
        destination_db = target_dir / "runtime.db"
        descriptor = os.open(destination_db, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with source_db.open("rb") as origin, os.fdopen(descriptor, "wb") as target:
            shutil.copyfileobj(origin, target, 1024 * 1024)
            target.flush()
            os.fsync(target.fileno())
        if sha256(destination_db) != manifest["database"]["sha256"]:
            raise Refused("restored bytes differ from the verified backup")
        inspected = inspect_database(destination_db)
        return {"restored": True, "destination": str(target_dir), **inspected,
                "database_sha256": manifest["database"]["sha256"],
                "service_started": False,
                "note": "New offline state only. Stop the old service before operator-controlled activation."}
    except BaseException:
        shutil.rmtree(target_dir)
        raise


def scheduled_backup(state_dir: Path, directory: Path, source: Path, keep: int = 7) -> dict:
    """Create one scheduled backup while enforcing a non-destructive slot limit.

    This deliberately does not implement automatic pruning. A generated-name
    incomplete or malformed entry reserves a slot too, so interrupted runs cannot
    grow storage without bound. The operator must inspect/move old slots before
    the next run when capacity is reached. Unknown entries are never modified.
    """
    if isinstance(keep, bool) or not 1 <= keep <= 31:
        raise Refused("--keep must be between 1 and 31 scheduled backup slots")
    parent = private_dir(directory)
    state = private_dir(state_dir)
    if parent == state or state in parent.parents:
        raise Refused("scheduled backup parent must be outside the live state directory")
    # This is a Linux-local advisory lock for this command, not a distributed lock.
    lock_path = parent / SCHEDULED_LOCK
    no_links(lock_path)
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise Refused("scheduled backup lock must be a private single-link regular file")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise Refused("another scheduled backup is in progress; no duplicate run started") from error
        entries = sorted(parent.iterdir(), key=lambda path: path.name)
        slots = [entry for entry in entries if SCHEDULED_NAME.fullmatch(entry.name)]
        warnings = []
        valid = 0
        for entry in entries:
            if entry.name == SCHEDULED_LOCK:
                continue
            if not SCHEDULED_NAME.fullmatch(entry.name):
                warnings.append({"name": entry.name, "status": "unmanaged entry preserved"})
                continue
            try:
                old = verify_backup(entry)
                expected_marker = {"format": "f1-scheduled-backup-v1", "directory_name": entry.name,
                                   "retention": "bounded-admission-no-automatic-delete", "release_commit": PIN}
                if old.get("scheduler") != expected_marker:
                    raise Refused("scheduler marker missing or different")
                valid += 1
            except (Refused, OSError, sqlite3.Error, ValueError):
                warnings.append({"name": entry.name,
                                 "status": "reserved slot is unverified/incomplete; preserved for operator inspection"})
        if len(slots) >= keep:
            raise Refused("scheduled backup capacity %d reached (%d reserved slots, %d verified); no backups deleted; inspect and move old slots before the next run" % (keep, len(slots), valid))
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        name = "scheduled-" + stamp + "-" + secrets.token_hex(4)
        destination = parent / name
        manifest = backup(state, destination, source)
        # If interrupted before this atomic write, the generated name still
        # reserves capacity and the incomplete backup is never auto-deleted.
        manifest["scheduler"] = {"format": "f1-scheduled-backup-v1", "directory_name": name,
                                 "retention": "bounded-admission-no-automatic-delete", "release_commit": PIN}
        write_json(destination / "manifest.json", manifest)
        verify_backup(destination)
        return {"created": str(destination), "database": manifest["database"],
                "reserved_slots": len(slots) + 1, "slot_limit": keep,
                "automatic_deletion": False, "warnings": warnings[:32],
                "warnings_omitted": max(0, len(warnings) - 32),
                "next_step": "Inspect and move older scheduled backups to private archival storage before the slot limit is reached."}
    finally:
        os.close(descriptor)


def snapshot_freshness(recorded: dict, now: float | None = None) -> dict:
    if recorded.get("format") != "f1-ops-snapshot-v1" or not isinstance(recorded.get("runtime"), dict):
        raise Refused("unrecognized snapshot format")
    measured = recorded["runtime"].get("measured_at")
    if not isinstance(measured, (int, float)) or isinstance(measured, bool):
        raise Refused("snapshot has no measurement timestamp")
    age = (time.time() if now is None else now) - measured
    if not math.isfinite(age):
        raise Refused("invalid snapshot timestamp")
    return {"age_seconds": age, "stale": age > 120, "clock_ahead": age < -5}


HTML = r'''<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<title>F1 · لوحة الحالة الخاصة</title>
<style>
:root{color-scheme:dark;--bg:#07111f;--card:#102138;--blue:#42c9ff;--text:#e6f3ff;--dim:#a5bbd3;--line:#255577}*{box-sizing:border-box}body{margin:0;font:16px/1.65 system-ui,Arial,sans-serif;background:radial-gradient(ellipse at top,#133252,var(--bg) 65%);color:var(--text)}main{max-width:1180px;margin:auto;padding:40px 22px}header{border-bottom:1px solid var(--line);padding-bottom:25px;margin-bottom:24px}.eyebrow{font:13px ui-monospace,monospace;color:var(--blue);letter-spacing:.16em}h1{margin:8px 0;font-size:34px}p{margin:8px 0}.muted{color:var(--dim)}.tag{display:inline-block;padding:5px 13px;border:1px solid var(--blue);border-radius:40px;font-size:13px;color:var(--blue)}.warning{padding:14px 18px;border-inline-start:3px solid #f1ba63;background:#2c241b;margin:20px 0;border-radius:6px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:15px}.card{padding:22px;border:1px solid var(--line);border-radius:14px;background:linear-gradient(150deg,#10283e,#0a1728);box-shadow:0 5px 25px #0003}.label{font-size:14px;color:var(--dim)}.value{font-size:30px;font-weight:650;color:var(--blue);margin-top:9px;overflow-wrap:anywhere;direction:ltr;text-align:right}.detail{font-size:12px;color:var(--dim);margin-top:8px}code{direction:ltr;unicode-bidi:embed;overflow-wrap:anywhere;color:#c4e7ff}footer{font-size:13px;margin-top:30px;color:var(--dim)}input{display:block;margin-top:12px;max-width:100%;color:var(--text)}button{background:#153d5c;color:var(--text);border:1px solid var(--blue);padding:8px 16px;border-radius:8px;font:inherit}#error{color:#ffacac}#freshness{font-weight:600}section.meta{padding:20px 0}a{color:var(--blue)}@media(max-width:550px){h1{font-size:27px}main{padding:24px 15px}}@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style></head><body><main>
<header><span class="eyebrow">F1 OPERATIONS / 0.2.3</span><h1>لوحة الحالة الخاصة</h1><span class="tag">لقطة محلية · Offline snapshot</span><p class="muted">عرض بيانات مصدّرة من الخدمة. لا اتصال بخادم ولا تحديث تلقائي للقياسات.</p></header>
<div class="warning"><div id="freshness">جارٍ قراءة اللقطة…</div><div id="timestamp"></div><div class="detail">مرور الوقت يحدّث عمر اللقطة فقط. أعد تصدير JSON لتحصل على قياس جديد.</div></div>
<div class="grid">
<div class="card"><div class="label">المشرف / Supervisor</div><div class="value" id="supervisor">—</div><div class="detail" id="uptime"></div></div>
<div class="card"><div class="label">العاملون / Workers</div><div class="value" id="workers">—</div><div class="detail">عدد مسجّل من runtime؛ يحتاج فحص العمليات للتحقق المستقل.</div></div>
<div class="card"><div class="label">المهام المكتملة / Done</div><div class="value" id="done">—</div><div class="detail" id="queue"></div></div>
<div class="card"><div class="label">المهام المتوقفة نهائيًا / Dead</div><div class="value" id="dead">—</div><div class="detail">القبول يتطلب فحص سبب كل مهمة ميتة.</div></div>
<div class="card"><div class="label">توافر المشرف المرصود</div><div class="value" id="availability">—</div><div class="detail" id="span"></div></div>
<div class="card"><div class="label">زمن المهمة p95</div><div class="value" id="latency">—</div><div class="detail" id="samples"></div></div>
<div class="card"><div class="label">متوسط استعادة المهمة / MTTR</div><div class="value" id="mttr">—</div><div class="detail" id="recovered"></div></div>
<div class="card"><div class="label">انقطاع المشرف المسجّل</div><div class="value" id="outage">—</div><div class="detail">قياس داخلي يعتمد ساعة النظام والنبضات.</div></div>
</div>
<section class="meta"><p>الإصدار: <code id="version">—</code></p><p>SHA المتوقع: <code id="expected">—</code></p><p>SHA المرصود عبر Git: <code id="observed">—</code></p><p id="identity" class="muted"></p>
<label for="snapshotFile">استيراد لقطة JSON جديدة / Import newer snapshot</label><input id="snapshotFile" type="file" accept="application/json,.json"><p id="error" role="alert"></p></section>
<footer>توافر الخدمة الخارجي، اختبار 48 ساعة، جاهزية النماذج وتكلفة الاستضافة غير مُثبتة بهذه اللوحة. الأرقام من سجل runtime؛ لا تُفسَّر كضمان تشغيل دائم. لا تُعرض حمولات المهام أو المفاتيح.</footer>
<script id="initial-data" type="application/json">__SNAPSHOT_JSON__</script>
<script>
'use strict';let current=null;const el=id=>document.getElementById(id);const put=(id,value)=>{el(id).textContent=String(value??'غير مقاس / Not measured')};const num=v=>typeof v==='number'&&Number.isFinite(v);const seconds=v=>num(v)?v.toFixed(2)+' s':'غير مقاس';
function validate(s){if(!s||s.format!=='f1-ops-snapshot-v1'||!s.runtime||!num(s.runtime.measured_at))throw new Error('صيغة لقطة غير صالحة / Invalid snapshot');return s}
function age(){if(!current)return;const t=current.runtime.measured_at;const a=Date.now()/1000-t;put('freshness',a < -5?'اختلاف الساعة / Clock discrepancy':a>120?'لقطة قديمة — أعد التصدير / STALE':'لقطة حديثة وقت القياس / Recent snapshot');put('timestamp',new Date(t*1000).toISOString()+' · عمر اللقطة: '+Math.max(0,Math.floor(a))+' s')}
function draw(s){current=validate(s);const r=s.runtime,sp=r.supervisor||{},t=r.tasks||{},rec=r.recovery||{},lat=(r.latency_seconds||{}).total||{},i=s.source_verification||{};put('supervisor',sp.running===true?'RUNNING':sp.running===false?'DOWN':'UNKNOWN');put('uptime','Uptime: '+seconds(sp.uptime_seconds));put('workers',(r.workers||{}).alive);put('done',t.done);put('dead',t.dead);put('queue','Queued: '+String(t.queued??'?')+' · Leased: '+String(t.leased??'?'));put('availability',num(sp.availability)?(sp.availability*100).toFixed(3)+'%':'غير مقاس');put('span','Observed: '+seconds(sp.observed_seconds));put('latency',seconds(lat.p95));put('samples','Samples: '+String(lat.samples??'?'));put('mttr',seconds(rec.mttr_seconds));put('recovered','Recovered: '+String(rec.recovered??'?')+' · Resumed: '+String(rec.resumed??'?'));put('outage',seconds(sp.outage_seconds));put('version',(r.source||{}).version);put('expected',i.expected_commit);put('observed',i.observed_git_sha??'UNKNOWN — غير متاح');put('identity',i.core_hashes_verified===true?'تحقق جامع اللقطة من بصمات ملفات runtime الثلاثة. غياب SHA لا يثبت هوية المستودع كاملة.':'هوية المصدر غير متحققة.');age();put('error','')}
try{draw(JSON.parse(el('initial-data').textContent))}catch(e){put('error',e.message)}
el('snapshotFile').addEventListener('change',async event=>{const file=event.target.files[0];if(!file)return;try{if(file.size>8388608)throw new Error('الملف أكبر من 8 MiB');draw(JSON.parse(await file.text()))}catch(e){put('error',e.message)}});setInterval(age,1000);
</script></main></body></html>'''


def dashboard(snapshot_path: Path, output: Path) -> dict:
    recorded = read_json(snapshot_path)
    freshness = snapshot_freshness(recorded)
    # The JSON remains data, even if an imported field includes HTML/script text.
    payload = json.dumps(recorded, ensure_ascii=False, allow_nan=False).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    atomic_private_write(output, HTML.replace("__SNAPSHOT_JSON__", payload))
    return {"dashboard": str(output), "mode": "offline snapshot; no network listener", **freshness}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    snap = commands.add_parser("snapshot", help="Export the existing runtime status")
    snap.add_argument("--source", type=Path, required=True)
    snap.add_argument("--state-dir", type=Path, required=True)
    snap.add_argument("--output", type=Path, required=True)
    copy = commands.add_parser("backup", help="Create a new consistent private database backup")
    copy.add_argument("--state-dir", type=Path, required=True)
    copy.add_argument("--output", type=Path, required=True)
    copy.add_argument("--source", type=Path)
    scheduled = commands.add_parser("scheduled-backup", help="Create at most --keep scheduled backups; never automatically deletes old data")
    scheduled.add_argument("--state-dir", type=Path, required=True)
    scheduled.add_argument("--directory", type=Path, required=True)
    scheduled.add_argument("--source", type=Path, required=True)
    scheduled.add_argument("--keep", type=int, default=7, help="1–31 reserved slots, default 7; reaching the limit refuses new creation")
    verify = commands.add_parser("verify-backup")
    verify.add_argument("--backup", type=Path, required=True)
    recover = commands.add_parser("restore", help="Restore into a NEW offline state directory")
    recover.add_argument("--backup", type=Path, required=True)
    recover.add_argument("--destination", type=Path, required=True)
    html = commands.add_parser("dashboard", help="Generate a private offline HTML dashboard")
    html.add_argument("--snapshot", type=Path, required=True)
    html.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        if args.command == "snapshot":
            value = snapshot(args.source, args.state_dir, args.output)
            summary = {"written": str(args.output), "measured_at": value["runtime"]["measured_at"],
                       "source_verification": value["source_verification"]}
        elif args.command == "backup":
            value = backup(args.state_dir, args.output, args.source)
            summary = {"created": str(args.output), "database": value["database"], "tasks": value["tasks"]}
        elif args.command == "verify-backup":
            value = verify_backup(args.backup)
            summary = {"valid": True, "database": value["database"], "tasks": value["tasks"]}
        elif args.command == "scheduled-backup":
            summary = scheduled_backup(args.state_dir, args.directory, args.source, args.keep)
        elif args.command == "restore":
            summary = restore(args.backup, args.destination)
        else:
            summary = dashboard(args.snapshot, args.output)
        print(json.dumps(summary, ensure_ascii=False, sort_keys=True, allow_nan=False))
        return 0
    except (Refused, OSError, sqlite3.Error, subprocess.SubprocessError, ValueError) as error:
        print(json.dumps({"error": type(error).__name__, "detail": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
