"""F1 tool-gate fallback. Standard library only; never edit it in a live session.

settings.json runs it when hook.py did not print a JSON object, which a hook.py that
loaded always does. Exit 2 refuses the call when the event names "agent_id" anywhere,
so a broken hook.py never lets a subagent through. Only a whole JSON event without it,
the main session's, prints "main-session" and exits 0, and settings.json lets the call
take the normal permission flow only on that word: a fallback.py cut short refuses every
call. Stdin that is empty, unreadable or not one whole event object is refused with its
own message: hook.py read all or part of the event and gave no decision (an older or
broken hook.py, or settings.json and hook.py from different commits).
"""

import json
import sys

KEY = b'"agent_id"'
CHUNK = 1024 * 1024
PASS = "main-session"
SUBAGENT, UNREAD = 2, 3  # main() results; both exit 2
REASONS = {SUBAGENT: "hook.py failed to load; a call whose event names agent_id is refused.",
           UNREAD: "hook.py read the event and gave no decision (an older or broken hook.py); the call is refused."}


def main(stream):
    blocks, tail = [], b""
    try:
        while True:
            block = stream.read(CHUNK)
            if not block:
                break
            window = tail + block
            if KEY in window:
                return SUBAGENT
            tail = window[-len(KEY):]
            blocks.append(block)
        event = json.loads(b"".join(blocks))  # the rest of an event is not an event
    except BaseException:
        return UNREAD
    if not isinstance(event, dict) or "hook_event_name" not in event:
        return UNREAD
    return SUBAGENT if "agent_id" in event else 0  # a key written with escapes, or in UTF-16


if __name__ == "__main__":
    code = main(sys.stdin.buffer)
    if code:
        sys.stderr.write(f"F1: {REASONS[code]}\n")
        sys.exit(2)
    sys.stdout.write(PASS + "\n")
