"""Enable, check or remove the reviewed F1 automatic hooks in this Claude Code checkout, not globally.

    python3 -I scripts/install_f1_claude_auto.py            # enable (or update a copy it made)
    python3 -I scripts/install_f1_claude_auto.py --check    # exit 0 enabled, 1 not enabled or stale
    python3 -I scripts/install_f1_claude_auto.py --remove   # roll back: remove the copy it made

Claude Code reads `.claude/settings.local.json` in every session it starts in this checkout,
so F1 applies from the first message without `--settings`. The shared `.claude/settings.json`
stays untouched (it is frozen with the swarm experiment).

The file written is a byte copy of `.claude/f1-automatic/settings.json` as committed at HEAD:
a working-tree edit, a link, or a settings file whose hooks do not all run
`.claude/f1-automatic/` is refused. The local file must be untracked and ignored by Git.
An existing local file is replaced only when it is an earlier copy made here (hooks only,
every command inside `.claude/f1-automatic/`), so an update after `git pull` keeps
`settings.json` and `hook.py` from the same commit. Any other local settings are preserved
and reported; integrate them by hand.

For a cloud environment, run the enable command from its setup script; the container is
fresh each time, so every session starts with the committed hooks.
"""

import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile


SOURCE = ".claude/f1-automatic/settings.json"
TARGET = ".claude/settings.local.json"
EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse")
MARK = "$CLAUDE_PROJECT_DIR/.claude/f1-automatic/"


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
                           *args], capture_output=True, check=False, timeout=30)


def _commands(document):
    """Every hook command of a settings document, or None when it is not hooks-only."""
    if not isinstance(document, dict) or set(document) != {"hooks"} or not isinstance(document["hooks"], dict):
        return None
    commands = []
    for groups in document["hooks"].values():
        if not isinstance(groups, list):
            return None
        for group in groups:
            hooks = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(hooks, list) or not hooks:
                return None
            for hook in hooks:
                command = hook.get("command") if isinstance(hook, dict) else None
                if not isinstance(command, str) or hook.get("type") != "command":
                    return None
                commands.append(command)
    return commands


def is_f1_copy(document):
    """A hooks-only settings document whose every command runs the F1 mode files."""
    commands = _commands(document)
    return bool(commands) and all(MARK in command for command in commands)


def reviewed_payload(root):
    """The committed F1 settings bytes; refuses a working-tree edit or an unexpected shape."""
    claude = root / ".claude"
    source = root / SOURCE
    for path in (claude, source.parent, source):
        if path.is_symlink():
            raise ValueError(f"refusing a linked path: {path.relative_to(root)}")
    if not stat.S_ISREG(source.lstat().st_mode):
        raise ValueError("the F1 settings file is not a regular file")
    committed = _git(root, "show", f"HEAD:{SOURCE}")
    if committed.returncode != 0:
        raise ValueError("the F1 settings file is not committed at HEAD")
    payload = source.read_bytes()
    if payload != committed.stdout:
        raise ValueError("the F1 settings file differs from HEAD; commit or discard the edit first")
    document = json.loads(payload)
    if not is_f1_copy(document) or set(document["hooks"]) != set(EVENTS):
        raise ValueError("expected exactly the F1 SessionStart, UserPromptSubmit and PreToolUse hooks")
    return payload


def _target_checks(root):
    target = root / TARGET
    if target.is_symlink():
        raise ValueError("refusing a linked local settings file")
    if _git(root, "ls-files", "--error-unmatch", "--", TARGET).returncode != 1:
        raise ValueError("the local settings file is tracked, or this is not a Git checkout")
    if _git(root, "check-ignore", "-q", "--", TARGET).returncode != 0:
        raise ValueError("the local settings file must be ignored by Git")
    if target.exists() and not stat.S_ISREG(target.lstat().st_mode):
        raise ValueError("the local settings path is not a regular file")
    return target


def _existing(target):
    try:
        return json.loads(target.read_bytes())
    except (OSError, ValueError):
        return None


def _write(target, payload):
    """Write through a new file in .claude/ and an atomic rename; mode 0600."""
    with tempfile.TemporaryDirectory(prefix=".f1-install-", dir=target.parent) as staging:
        candidate = Path(staging) / target.name
        with os.fdopen(os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
            handle.write(payload)
        os.replace(candidate, target)


def install(root, *, check=False, remove=False):
    root = Path(root)
    target = _target_checks(root)
    present = target.exists()
    current = _existing(target) if present else None
    if remove:
        if not present:
            return "not-enabled"
        if not is_f1_copy(current):
            raise ValueError("the local settings hold more than the F1 hooks; remove them by hand")
        target.unlink()
        return "removed"
    payload = reviewed_payload(root)
    if present and target.read_bytes() == payload:
        return "already-enabled"
    if present and not is_f1_copy(current):
        raise ValueError("existing local settings preserved; integrate the F1 hooks by hand")
    if check:
        return "stale" if present else "not-enabled"
    _write(target, payload)
    return "updated" if present else "enabled"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true", help="report only; change nothing")
    action.add_argument("--remove", action="store_true", help="remove a local copy made by this script")
    args = parser.parse_args(argv)
    try:
        result = install(Path(__file__).resolve().parents[1], check=args.check, remove=args.remove)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"F1 settings unchanged: {exc}", file=sys.stderr)
        return 2
    print(result)
    return 1 if result in ("not-enabled", "stale") and args.check else 0


if __name__ == "__main__":
    sys.exit(main())
