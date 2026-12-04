"""Enable the reviewed F1 hooks in this Claude Code checkout, not globally."""

import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile


def install(root, *, check=False):
    claude = root / ".claude"
    target = claude / "settings.local.json"
    source = claude / "f1-automatic" / "settings.json"
    if any(p.is_symlink() for p in (claude, source.parent, source, target)):
        raise ValueError("refusing a linked settings path")
    tracked = subprocess.run(
        ["git", "ls-files", "--error-unmatch", "--", ".claude/settings.local.json"],
        cwd=root, capture_output=True, check=False, timeout=10)
    if tracked.returncode != 1:
        raise ValueError("settings path is tracked or the checkout is invalid")
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "--", ".claude/settings.local.json"],
        cwd=root, capture_output=True, check=False, timeout=10)
    if ignored.returncode != 0:
        raise ValueError("local settings must already be excluded from Git")
    payload = source.read_bytes()
    prefix = 'python3 -I -B "$CLAUDE_PROJECT_DIR/.claude/f1-automatic/hook.py" '
    expected = {
        "SessionStart": [{"hooks": [{"type": "command", "command": prefix + "start", "timeout": 10}]}],
        "UserPromptSubmit": [{"hooks": [{"type": "command", "command": prefix + "prompt", "timeout": 10}]}],
        "PreToolUse": [{"matcher": "*", "hooks": [
            {"type": "command", "command": prefix + "tool || exit 2", "timeout": 10}]}],
    }
    if json.loads(payload) != {"hooks": expected}:
        raise ValueError("expected exactly the reviewed F1 lifecycle and tool hooks")
    if target.exists():
        if not stat.S_ISREG(target.lstat().st_mode) or target.read_bytes() != payload:
            raise ValueError("existing local settings preserved; integrate explicitly")
        return "already-enabled"
    if check:
        return "not-enabled"
    with tempfile.TemporaryDirectory(prefix=".f1-install-", dir=claude) as staging:
        candidate = Path(staging) / target.name
        with os.fdopen(os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
            handle.write(payload)
        os.link(candidate, target)  # Atomic, and never replaces a concurrently created file.
    return "enabled"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="do not change settings")
    args = parser.parse_args()
    try:
        result = install(Path(__file__).resolve().parents[1], check=args.check)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"F1 settings unchanged: {exc}", file=sys.stderr)
        return 2
    print(result)
    return int(result == "not-enabled")


if __name__ == "__main__":
    sys.exit(main())
