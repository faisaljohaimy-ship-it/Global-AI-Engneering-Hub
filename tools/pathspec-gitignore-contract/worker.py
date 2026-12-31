"""Match supplied path strings with the reviewed PathSpec simple backend."""

import json
import sys


VERSION = "1.1.1"


def main():
    sys.path.insert(0, "/tool/pathspec.whl")
    from pathspec import GitIgnoreSpec, __version__

    if __version__ != VERSION:
        raise ValueError("unexpected PathSpec runtime version")
    contract = json.load(sys.stdin)
    rule = GitIgnoreSpec.from_lines(contract["patterns"], backend="simple")
    observed = [
        {"path": case["path"], "ignored": rule.match_file(case["path"], separators=("/",))}
        for case in contract["expectations"]
    ]
    mismatches = [
        {**actual, "expected_ignored": expected["ignored"]}
        for expected, actual in zip(contract["expectations"], observed, strict=True)
        if actual["ignored"] != expected["ignored"]
    ]
    print(json.dumps({
        "status": "mismatch" if mismatches else "matched", "version": VERSION, "backend": "simple",
        "checked": len(observed), "observed": observed, "mismatches": mismatches,
    }, ensure_ascii=False))
    return 1 if mismatches else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ImportError, ValueError, RecursionError):
        print(json.dumps({"status": "refused", "reason": "invalid GitIgnoreSpec pattern or runtime"}))
        sys.exit(2)
