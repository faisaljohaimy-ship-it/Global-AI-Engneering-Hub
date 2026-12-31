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
program makes meanwhile is kept; if a step fails after the move, the file is put back, or kept
in the `.claude/.f1-install-*` folder the error names. Any other local settings are preserved
and reported; integrate them by hand. Claude Code saves "don't ask again" permission rules in
the same file, so after it does, the copy is "other local settings" too.

For a cloud environment, run the enable command from its setup script; the container is
fresh each time, so every session starts with the committed hooks.
"""

import argparse
import contextlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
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
    # No fsmonitor, hook or signature program runs, and `git log` output does not depend on the user's config.
    return subprocess.run(["git", "-C", str(root), "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
                           "-c", "log.showRoot=true", "-c", "log.showSignature=false", *args], input=data,
                          capture_output=True, check=False, timeout=30)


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

    Every ref (branches, tags, remote branches, the stash) and reflog entry is searched, so a copy
    made on another branch or before an amend is still recognised; both sides of each change are
    read, so a version at a root or at a shallow-clone boundary counts too. The newest HISTORY
    commits that change the settings are looked at.
    """
    blob = _git(root, "hash-object", "--stdin", data=data)
    if blob.returncode != 0:
        return False
    # `-m` with log.diffMerges=separate shows a merge against each parent on every Git release
    # (`--diff-merges` needs Git 2.31), whatever the user's own log.diffMerges says.
    history = _git(root, "-c", "log.diffMerges=separate", "log", "--all", "--reflog", f"-n{HISTORY}", "--format=",
                   "--raw", "--no-abbrev", "--no-renames", "-m", "--", SOURCE)
    if history.returncode != 0:
        return False
    # ":<mode> <mode> <old blob> <new blob> <status>\t<path>"; a merge is shown against each parent.
    versions = {part.decode() for line in history.stdout.splitlines()
                if line.startswith(b":") and not line.startswith(b"::") for part in line.split()[2:4]}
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


class StateError(ValueError):
    """The local settings were changed or moved before the run failed; the message says where they are now."""


class Said(str):
    """A result already printed while signals were held; main does not print it again."""


@contextlib.contextmanager
def _signals_held():
    """Hold SIGINT, SIGTERM, SIGHUP and SIGQUIT until the end state is settled; they are delivered afterwards.

    An interrupt then never lands between moving the local file and putting it back. Where the
    platform cannot hold signals (Windows), the code below still marks the file as moved first.
    """
    held = {getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT") if hasattr(signal, name)}
    if not held or not hasattr(signal, "pthread_sigmask"):
        yield
        return
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, held)
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


def _write_new(path, data):
    """Create `path` (mode 0600) holding `data`, never over an existing file; a partial file is removed again."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        made = os.fstat(fd)
    except BaseException:
        os.close(fd)
        os.unlink(path)
        raise
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        try:
            now = os.lstat(path)
            if (now.st_dev, now.st_ino) == (made.st_dev, made.st_ino):
                os.unlink(path)
        except OSError:
            pass
        raise


def _create(source, target):
    """Make `target` hold `source`'s bytes unless a file is already there (FileExistsError).

    A hard link is atomic and needs no space for the bytes; on a filesystem without hard links the
    bytes go to a new file made exclusively, which is removed again if the write fails.
    """
    try:
        os.link(source, target)
    except FileExistsError:
        raise
    except OSError:
        _write_new(target, source.read_bytes())


def _put_back(aside, target):
    """True when the moved file is back at `target` and reads the same; False when it is still only in `aside`."""
    try:
        _create(aside, target)
        return target.read_bytes() == aside.read_bytes()
    except OSError:
        return False


def _kept(target, aside, payload, exc):
    """The state after the moved file could not be put back, from what is at `target` now."""
    try:
        there = target.read_bytes() if os.path.lexists(target) else None
    except OSError:
        there = b""
    if there is None:
        return StateError(f"{TARGET} was moved to {aside} and could not be put back ({exc!r}); move that file back "
                          f"to {TARGET}")
    if payload is not None and there == payload:
        return StateError(f"the F1 settings were updated; the earlier copy is kept in {aside}")
    return StateError(f"{CHANGED}: a new file appeared at {TARGET} and was kept; the moved file is kept in {aside}")


def _say(message):
    """A message on stderr; if stderr is gone too, the exit code still tells."""
    try:
        print(message, file=sys.stderr, flush=True)
    except OSError:
        pass


def _put(target, payload, current, done):
    """Change the local settings and say the outcome before held signals are released: a held SIGTERM,
    SIGHUP or SIGQUIT ends the process as soon as they are, so the state is said first, success or not.

    A StateError names the state the error left. Any other error comes after the earlier file was put back
    (or before it was moved), so nothing changed. Once the change is made, a result that cannot be printed
    (stdout closed or full) is reported as exactly that, never as no change.
    """
    with _signals_held():
        try:
            _put_held(target, payload, current)
        except StateError as exc:
            _say(f"F1 settings: {exc}")
            exc.reported = True
            raise
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            _say(f"F1 settings unchanged: {exc}")
            exc.reported = True
            raise
        try:
            print(done, flush=True)
        except OSError as exc:
            _say(f"F1 settings {done}; the result could not be printed: {exc}")
            error = StateError(f"{done}; the result could not be printed")
            error.reported = True
            raise error from exc
        return Said(done)


def _left_behind(target):
    """A local settings file an earlier, killed or failed run moved aside and did not put back."""
    return sorted(path for path in target.parent.glob(".f1-install-*/previous.json") if os.path.lexists(path))


def _put_held(target, payload, current):
    """Write `payload` (None: remove) at `target` only while it still holds `current` (None: absent).

    Works in a new ignored `.claude/.f1-install-*` folder. The new copy (mode 0600) is written there
    first; then the existing file is moved there with an atomic rename and compared again, and the
    new copy is linked in, which fails rather than overwrite a file made meanwhile. If anything goes
    wrong after the move (a full disk, an interrupt, a file that appeared), the moved file is put
    back; when that cannot be confirmed, the folder is kept and the error names it. The folder is
    deleted only once the end state is confirmed, so the moved file is never lost; if the process
    is killed meanwhile, the folder stays. Interrupts are held until the end (`_signals_held`).
    """
    staging = Path(tempfile.mkdtemp(prefix=".f1-install-", dir=target.parent))
    aside = staging / "previous.json"
    keep = False
    try:
        candidate = None
        if payload is not None:
            candidate = staging / target.name
            _write_new(candidate, payload)  # before the existing file is touched
        if current is None:
            try:
                _create(candidate, target)
            except FileExistsError:
                raise ValueError(f"{CHANGED}; the new file was kept") from None
            return
        keep = True  # from the rename until the end state is confirmed, `aside` may be the only copy
        try:
            os.rename(target, aside)
        except BaseException as exc:
            if not os.path.lexists(aside):  # not moved: nothing changed
                keep = False
                if isinstance(exc, FileNotFoundError):
                    raise ValueError(f"{CHANGED}; nothing was changed, run it again") from None
                raise
            keep = not _put_back(aside, target)  # moved, then interrupted before the next line
            if keep:
                raise _kept(target, aside, payload, exc) from exc
            raise
        try:
            changed = aside.read_bytes() != current
            if not changed and candidate is not None:
                _create(candidate, target)
        except BaseException as exc:
            keep = not _put_back(aside, target)
            if keep:
                raise _kept(target, aside, payload, exc) from exc
            if isinstance(exc, FileExistsError):
                raise ValueError(f"{CHANGED}; nothing was changed") from None
            raise
        if changed:
            keep = not _put_back(aside, target)
            if keep:
                raise _kept(target, aside, payload, None)
            raise ValueError(f"{CHANGED}; nothing was changed")
        done = "updated" if payload is not None else "removed"
        try:
            keep = aside.read_bytes() != current  # a program that held the file open wrote to it meanwhile
        except OSError as exc:
            raise StateError(f"the F1 settings were {done}; the earlier copy in {aside} could not be read "
                             f"again ({exc!r}) and is kept") from exc
        if keep:
            raise StateError(f"the F1 settings were {done}, but another program wrote to the earlier file "
                             f"meanwhile; it is kept in {aside}")
    finally:
        if not keep:
            shutil.rmtree(staging, ignore_errors=True)


def install(root, *, check=False, remove=False):
    root = Path(root)
    target = _target_checks(root)
    for path in _left_behind(target):
        raise ValueError(f"an earlier run kept a copy of the local settings in {path}; restore or delete it "
                         "by hand, then run the installer again")
    present = target.exists()
    current = target.read_bytes() if present else None
    if remove:
        if not present:
            return "not-enabled"
        if not made_here(root, current):
            raise _not_made_here(current, "the local settings are not a copy made by this script; remove them by hand")
        return _put(target, None, current, "removed")
    payload = reviewed_payload(root)
    if present and current == payload:
        return "already-enabled"
    if present and not made_here(root, current):
        raise _not_made_here(current, "existing local settings preserved; integrate the F1 hooks by hand")
    if check:
        return "stale" if present else "not-enabled"
    return _put(target, payload, current, "updated" if present else "enabled")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true", help="report only; change nothing")
    action.add_argument("--remove", action="store_true", help="remove a local copy made by this script")
    args = parser.parse_args(argv)
    try:
        result = install(Path(__file__).resolve().parents[1], check=args.check, remove=args.remove)
    except StateError as exc:
        if not getattr(exc, "reported", False):
            print(f"F1 settings: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt as exc:
        # A held interrupt is delivered once the end state is settled, on top of any error raised then.
        state = exc.__context__
        if isinstance(state, StateError):
            if not getattr(state, "reported", False):
                print(f"F1 settings: {state}", file=sys.stderr)
        elif isinstance(state, (OSError, ValueError, subprocess.SubprocessError)):
            if not getattr(state, "reported", False):
                print(f"F1 settings unchanged: {state}", file=sys.stderr)
        else:
            print("F1 settings: interrupted; run --check to see the state", file=sys.stderr)
        return 130
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        if not getattr(exc, "reported", False):
            print(f"F1 settings unchanged: {exc}", file=sys.stderr)
        return 2
    if not isinstance(result, Said):
        print(result)
    return 1 if result in ("not-enabled", "stale") and args.check else 0


if __name__ == "__main__":
    sys.exit(main())
