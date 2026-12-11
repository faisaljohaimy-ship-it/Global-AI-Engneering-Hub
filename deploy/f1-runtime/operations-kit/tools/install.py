#!/usr/bin/env python3
"""Prepare or install the F1 operations kit on a previously authorized Linux host.

Default: inspect and print a plan. --stage-dir writes a new isolated staging tree.
--apply installs files only; --start explicitly starts runtime and snapshot timer.
No provider API, purchase, package installation or network request is performed.
"""
import argparse
import datetime
import grp
import json
import os
from pathlib import Path
import pwd
import shutil
import stat
import subprocess
import sys

from source_guard import check_source, PIN, KIT

UNITS = ("f1-runtime.service", "f1-snapshot.service", "f1-snapshot.timer", "f1-soak.service",
         "f1-backup.service", "f1-backup.timer")


def command(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=120)


def make_layout(destination, identity):
    """Write a fresh tree; never overwrite a previous installation or unit."""
    destination = Path(destination)
    operations = destination / "opt/f1/ops"
    units = destination / "etc/systemd/system"
    if operations.exists() or operations.is_symlink():
        raise ValueError("operations destination already exists; preserve it and review upgrade separately")
    for name in UNITS:
        path = units / name
        if path.exists() or path.is_symlink():
            raise ValueError("unit already exists: " + str(path))
    # Source files are never copied or replaced by this installer.
    operations.mkdir(parents=True, mode=0o755)
    for directory in ("tools", "systemd", "reference", "docs", "prompts"):
        shutil.copytree(KIT / directory, operations / directory)
    for path in operations.rglob("*"):
        if path.is_symlink():
            raise ValueError("kit must not contain symlinks")
        os.chmod(path, 0o755 if path.is_dir() or path.suffix == ".sh" else 0o644)
    (operations / "installation.json").write_text(json.dumps({
        "installed_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "source": identity, "kit_version": "1.0.0", "host_acceptance": "NOT_RUN"
    }, indent=2) + "\n")
    units.mkdir(parents=True, exist_ok=True)
    for name in UNITS:
        shutil.copyfile(KIT / "systemd" / name, units / name)
        os.chmod(units / name, 0o644)
    return operations


def validate_host():
    if os.geteuid() != 0:
        raise ValueError("--apply requires root on the authorized target host")
    if not Path("/run/systemd/system").is_dir():
        raise ValueError("systemd must be running as the system service manager")
    actual = command("/usr/bin/python3", "-c", "import sys; print('%s.%s' % sys.version_info[:2])").stdout.strip()
    if tuple(map(int, actual.split("."))) < (3, 12):
        raise ValueError("/usr/bin/python3 must be version 3.12 or later")
    # Local WAL database, not a shared network filesystem.
    filesystem = command("findmnt", "-n", "-o", "FSTYPE", "-T", "/var/lib").stdout.strip()
    if filesystem not in {"ext4", "xfs", "btrfs", "zfs"}:
        raise ValueError("unreviewed /var/lib filesystem: " + filesystem)
    for path in (Path("/opt/f1/ops"), *(Path("/etc/systemd/system") / n for n in UNITS)):
        if path.exists() or path.is_symlink():
            raise ValueError("existing installation preserved: " + str(path))
    account = None
    try:
        account = pwd.getpwnam("f1")
        if account.pw_uid == 0 or account.pw_uid >= 1000 or account.pw_shell not in {
            "/usr/sbin/nologin", "/sbin/nologin", "/bin/false"}:
            raise ValueError("existing f1 account is not a non-login system account")
        try:
            if grp.getgrnam("f1").gr_gid != account.pw_gid:
                raise ValueError("existing f1 account does not use the f1 primary group")
        except KeyError as error:
            raise ValueError("existing f1 group is missing") from error
    except KeyError:
        pass
    for name in ("f1-runtime", "f1-evidence", "f1-backups"):
        path = Path("/var/lib") / name
        if path.exists() or path.is_symlink():
            info = path.lstat()
            if account is None or not stat.S_ISDIR(info.st_mode) or info.st_uid != account.pw_uid or stat.S_IMODE(info.st_mode) != 0o700:
                raise ValueError("existing private state has unexpected ownership or permissions: " + str(path))
            if any(path.iterdir()):
                raise ValueError("fresh installer refuses nonempty existing state; back up and review adoption separately: " + str(path))
    return account


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=Path("/opt/f1/hub"))
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--stage-dir", type=Path)
    mode.add_argument("--apply", action="store_true")
    p.add_argument("--start", action="store_true")
    a = p.parse_args()
    try:
        if a.start and not a.apply:
            raise ValueError("--start requires --apply")
        source = a.source.absolute()
        if a.apply and source != Path("/opt/f1/hub"):
            raise ValueError("host source must be /opt/f1/hub; no alternate project is installed")
        identity = check_source(source, checkout=True, require_root=a.apply)
        print(json.dumps({"action": "install" if a.apply else "stage" if a.stage_dir else "plan",
                          "source": str(source), "identity": identity, "workers": 2,
                          "network": "private, AF_UNIX only", "start": a.start,
                          "soak": "installed, not enabled or started", "units": UNITS}, indent=2))
        if a.stage_dir:
            stage = a.stage_dir.absolute()
            if stage.exists() or stage.is_symlink():
                raise ValueError("stage directory must not exist")
            stage.mkdir(mode=0o700, parents=True)
            make_layout(stage, identity)
            print("STAGED_ONLY: no system changes or service execution")
        elif a.apply:
            account = validate_host()
            if account is None:
                command("useradd", "--system", "--user-group", "--home-dir", "/var/lib/f1-runtime",
                        "--no-create-home", "--shell", "/usr/sbin/nologin", "f1")
                account = pwd.getpwnam("f1")
            make_layout(Path("/"), identity)
            for name in ("f1-runtime", "f1-evidence", "f1-backups"):
                path = Path("/var/lib") / name
                path.mkdir(mode=0o700, exist_ok=True)
                os.chown(path, account.pw_uid, account.pw_gid)
                os.chmod(path, 0o700)
            command("systemd-analyze", "verify", *("/etc/systemd/system/" + n for n in UNITS))
            command("systemctl", "daemon-reload")
            if a.start:
                command("systemctl", "enable", "--now", "f1-runtime.service", "f1-snapshot.timer")
                command("systemctl", "is-active", "--quiet", "f1-runtime.service")
            print("INSTALL_COMPLETE: host acceptance and 48-hour drill remain unverified")
        return 0
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print("INSTALL STOPPED: " + str(error) + ". Existing state is preserved; inspect any partial files before retrying.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
