"""F1 tool-gate fallback. Standard library only; never edit it in a live session.

settings.json runs it when hook.py did not print a JSON object, which a hook.py that
loaded always does: then hook.py is missing, cut short, empty or broken, and the
event is still unread on stdin. Exit 2 refuses the call when the event names
"agent_id" anywhere, so a broken hook.py never lets a subagent through. Any other
event, the main session's, prints "main-session" and exits 0: settings.json lets the
call take the normal permission flow only on that word, so a fallback.py that is
itself cut short refuses every call. An empty or unreadable stdin is refused with its
own message: then hook.py read the event and gave no decision (an older or broken
hook.py, or settings.json and hook.py from different commits), and nothing shows
whose event it was.
"""

import sys

KEY = b'"agent_id"'
CHUNK = 1024 * 1024
PASS = "main-session"
SUBAGENT, UNREAD = 2, 3  # main() results; both exit 2
REASONS = {SUBAGENT: "hook.py failed to load; a subagent tool call is refused.",
           UNREAD: "hook.py read the event and gave no decision (an older or broken hook.py); the call is refused."}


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
                return SUBAGENT
            tail = window[-len(KEY):]
    except BaseException:
        return UNREAD
    return 0 if seen else UNREAD


if __name__ == "__main__":
    code = main(sys.stdin.buffer)
    if code:
        sys.stderr.write(f"F1: {REASONS[code]}\n")
        sys.exit(2)
    sys.stdout.write(PASS + "\n")
