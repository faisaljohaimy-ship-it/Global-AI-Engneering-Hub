"""F1 tool-gate fallback. Standard library only; never edit it in a live session.

settings.json runs it only when hook.py exits non-zero, which hook.py never does once
it has loaded: it decides every call with exit 0. A non-zero exit therefore means
hook.py could not load (missing, a syntax error, a broken edit), and the event is still
unread on stdin. Exit 2 refuses the call when the event names "agent_id" anywhere, so
a broken hook.py never lets a subagent through; any other event, the main session's,
gets exit 0 and the normal permission flow. An empty or unreadable stdin is refused:
then the event was consumed before the failure and nothing shows whose it was.
"""

import sys

KEY = b'"agent_id"'
CHUNK = 1024 * 1024


def main(stream):
    tail, seen = b"", 0
    try:
        while True:
            block = stream.read(CHUNK)
            if not block:
                break
            seen += len(block)
            window = tail + block
            if KEY in window:
                return 2
            tail = window[-len(KEY):]
    except BaseException:
        return 2
    return 0 if seen else 2


if __name__ == "__main__":
    code = main(sys.stdin.buffer)
    if code:
        sys.stderr.write("F1: hook.py failed to load; a subagent tool call is refused.\n")
    sys.exit(code)
