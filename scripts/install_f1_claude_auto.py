"""Enable, check or remove the reviewed F1 automatic hooks in this Claude Code checkout, not globally.

    python3 -I scripts/install_f1_claude_auto.py            # enable (or update a copy it made)
    python3 -I scripts/install_f1_claude_auto.py --check    # exit 0 enabled, 1 not enabled or stale
    python3 -I scripts/install_f1_claude_auto.py --remove   # roll back: remove the copy it made

Claude Code reads `.claude/settings.local.json` in every session it starts in this checkout,
so F1 applies from the first message without `--settings`. The shared `.claude/settings.json`
stays untouched (it is frozen with the swarm experiment).

The file written is a byte copy of `.claude/f1-automatic/settings.json` as committed at HEAD.
It is refused when any file of the mode (settings, hook, fallback, tool map) has a working-tree
edit or is a link, or when the settings are not exactly the reviewed hook commands below. The
local file must be untracked and ignored by Git. An existing local file is replaced or removed
only when it is byte for byte a committed version of the F1 settings in any branch, tag or
reflog entry of this checkout (an earlier copy made here), so an update after `git pull`, a
branch switch or an amend keeps `settings.json` and `hook.py` from the same commit. The file
is moved aside and compared again just before it is replaced or removed, so a change another
program makes meanwhile is kept. Any other local settings are preserved and reported;
integrate them by hand.

For a cloud environment, run the enable command from its setup script; the container is
fresh each time, so every session starts with the committed hooks.
"""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile


SOURCE = ".claude/f1-automatic/settings.json"
# Every file the hooks run or read: each must be exactly as committed at HEAD.
MODE_FILES = (SOURCE, ".claude/f1-automatic/hook.py", ".claude/f1-automatic/fallback.py",
              ".claude/f1-automatic/tool-map.json")
TARGET = ".claude/settings.local.json"
_RUN = 'python3 -I -B "$CLAUDE_PROJECT_DIR/.claude/f1-automatic/'
# The reviewed hook command of each event, exactly. A change to the commands in settings.json is a
# change to this table too, so it is reviewed with the installer, not inferred from its spelling.
COMMANDS = {
    "SessionStart": f'{_RUN}hook.py" start || exit 0',
    "UserPromptSubmit": f'{_RUN}hook.py" prompt || exit 0',
    "PreToolUse": (f'o=$({_RUN}hook.py" tool) && case $o in \'{{\'*) printf \'%s\\n\' "$o"; exit 0;; esac; '
                   f'r=$({_RUN}fallback.py") && [ "$r" = main-session ] && exit 0; '
                   "echo 'F1: the tool gate could not decide; the call is refused.' >&2; exit 2"),
}
EVENTS = tuple(COMMANDS)
HISTORY = 500  # commits looked at to recognise an earlier copy


def _git(root, *args, data=None):
    return subprocess.run(["git", "-C", str(root), "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
                           "-c", "log.showRoot=true", *args], input=data, capture_output=True, check=False,
                          timeout=30)


def is_f1_copy(document):
    """Exactly the reviewed hooks: per F1 event one group holding one command hook with the reviewed command."""
    if not isinstance(document, dict) or set(document) != {"hooks"}:
        return False
    hooks = document["hooks"]
    if not isinstance(hooks, dict) or set(hooks) != set(COMMANDS):
        return False
    for event, groups in hooks.items():
        if not isinstance(groups, list) or len(groups) != 1 or not isinstance(groups[0], dict):
            return False
        group = groups[0]
        if set(group) - {"hooks", "matcher"} or group.get("matcher", "*") != "*":
            return False
        if not isinstance(group.get("hooks"), list) or len(group["hooks"]) != 1:
            return False
        hook = group["hooks"][0]
        timeout = hook.get("timeout", 10) if isinstance(hook, dict) else None
        if (not isinstance(hook, dict) or set(hook) - {"type", "command", "timeout"} or hook.get("type") != "command"
                or hook.get("command") != COMMANDS[event]
                or type(timeout) is not int or not 1 <= timeout <= 60):
            return False
    return True


def _unconfirmed_f1(data):
    """A hooks-only file whose every command runs a file of the F1 folder: an F1 copy history cannot confirm."""
    try:
        document = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        return False
    if not isinstance(document, dict) or set(document) != {"hooks"} or not isinstance(document["hooks"], dict):
        return False
    commands = [hook.get("command") if isinstance(hook, dict) else None
                for groups in document["hooks"].values() if isinstance(groups, list)
                for group in groups if isinstance(group, dict) and isinstance(group.get("hooks"), list)
                for hook in group["hooks"]]
    return bool(commands) and all(isinstance(command, str) and re.search(r"/\.claude/f1-automatic/hook\.py\b", command)
                                  for command in commands)


def _not_made_here(data, other):
    if _unconfirmed_f1(data):
        return ValueError(f"{TARGET} looks like an F1 copy, but no version of {SOURCE} this checkout holds matches "
                          "it (a shallow clone, or older history); remove it by hand, then run the installer again")
    return ValueError(other)


def made_here(root, data):
    """True when `data` is byte for byte a version of the F1 settings committed in this checkout.

    Every branch, tag and reflog entry is searched, so a copy made on another branch or before an
    amend is still recognised; both sides of each change are read, so a version at a root or at a
    shallow-clone boundary counts too.
    """
    blob = _git(root, "hash-object", "--stdin", data=data)
    if blob.returncode != 0:
        return False
    history = _git(root, "log", "--all", "--reflog", f"-n{HISTORY}", "--format=", "--raw", "--no-abbrev",
                   "--no-renames", "-m", "--", SOURCE)
    if history.returncode != 0:
        return False
    versions = {part.decode() for line in history.stdout.splitlines() if line.startswith(b":")
                for part in line.split()[2:4]}
    versions.discard("0" * 40)
    return blob.stdout.strip().decode() in versions


def reviewed_payload(root):
    """The committed F1 settings bytes; refuses a working-tree edit or an unexpected shape."""
    claude = root / ".claude"
    source = root / SOURCE
    for path in (claude, source.parent):
        if path.is_symlink():
            raise ValueError(f"refusing a linked path: {path.relative_to(root)}")
    payload = None
    for name in MODE_FILES:
        path = root / name
        if path.is_symlink():
            raise ValueError(f"refusing a linked path: {name}")
        if not path.is_file() or not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError(f"{name} is not a regular file")
        committed = _git(root, "show", f"HEAD:{name}")
        if committed.returncode != 0:
            raise ValueError(f"{name} is not committed at HEAD")
        if path.read_bytes() != committed.stdout:
            raise ValueError(f"{name} differs from HEAD; commit or discard the edit first")
        if name == SOURCE:
            payload = committed.stdout  # the committed bytes, never a later read of the working tree
    if not is_f1_copy(json.loads(payload)):
        raise ValueError("expected exactly the reviewed F1 SessionStart, UserPromptSubmit and PreToolUse hooks")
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


CHANGED = "the local settings changed while the installer ran"


def _create(source, target):
    """Make `target` hold `source`'s bytes unless a file is already there (FileExistsError)."""
    try:
        os.link(source, target)
    except FileExistsError:
        raise
    except OSError:  # a filesystem without hard links: an exclusive create is still never an overwrite
        with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
            handle.write(source.read_bytes())


def _put(target, payload, current):
    """Write `payload` (None: remove) at `target` only while it still holds `current` (None: absent).

    Works in a new ignored `.claude/.f1-install-*` folder. The existing file is moved there with an
    atomic rename and compared again; the new copy (mode 0600) is linked in, which fails rather than
    overwrite a file made meanwhile. If another program changed the file during the run, it is put
    back; if a new file appeared in its place as well, the moved one stays in that folder, named.
    """
    staging = Path(tempfile.mkdtemp(prefix=".f1-install-", dir=target.parent))
    keep = False
    try:
        if current is not None:
            aside = staging / "previous.json"
            try:
                os.rename(target, aside)
            except FileNotFoundError:
                raise ValueError(f"{CHANGED}; nothing was changed, run it again") from None
            if aside.read_bytes() != current:
                try:
                    _create(aside, target)
                except FileExistsError:
                    keep = True
                    raise ValueError(f"{CHANGED} twice; the earlier file is kept in {aside}") from None
                raise ValueError(f"{CHANGED}; nothing was changed")
        if payload is not None:
            candidate = staging / target.name
            with os.fdopen(os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
                handle.write(payload)
            try:
                _create(candidate, target)
            except FileExistsError:
                raise ValueError(f"{CHANGED}; the new file was kept") from None
    finally:
        if not keep:
            shutil.rmtree(staging, ignore_errors=True)


def install(root, *, check=False, remove=False):
    root = Path(root)
    target = _target_checks(root)
    present = target.exists()
    current = target.read_bytes() if present else None
    if remove:
        if not present:
            return "not-enabled"
        if not made_here(root, current):
            raise _not_made_here(current, "the local settings are not a copy made by this script; remove them by hand")
        _put(target, None, current)
        return "removed"
    payload = reviewed_payload(root)
    if present and current == payload:
        return "already-enabled"
    if present and not made_here(root, current):
        raise _not_made_here(current, "existing local settings preserved; integrate the F1 hooks by hand")
    if check:
        return "stale" if present else "not-enabled"
    _put(target, payload, current)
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
