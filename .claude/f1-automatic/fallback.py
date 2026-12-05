"""F1 tool-gate fallback. Standard library only; never edit it in a live session.

settings.json runs it when hook.py did not print a JSON object, which a hook.py that
loaded always does: then hook.py is missing, cut short, empty or broken, and the
event is still unread on stdin. Exit 2 refuses the call when the event names
"agent_id" anywhere, so a broken hook.py never lets a subagent through. Any other
event, the main session's, prints "main-session" and exits 0: settings.json lets the
call take the normal permission flow only on that word, so a fallback.py that is
itself cut short refuses every call. An empty or unreadable stdin is refused: then
the event was consumed before the failure and nothing shows whose it was.
"""

import sys

KEY = b'"agent_id"'
CHUNK = 1024 * 1024
PASS = "main-session"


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
    else:
        sys.stdout.write(PASS + "\n")
    sys.exit(code)
