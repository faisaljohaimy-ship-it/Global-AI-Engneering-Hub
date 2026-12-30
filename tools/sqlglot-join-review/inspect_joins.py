"""Inspect parsed join syntax from stdin without executing SQL."""

import json
import sys

from sqlglot import __version__, exp, parse
from sqlglot.errors import ParseError


def review(text):
    statement_list = parse(text, read="postgres")
    if len(statement_list) != 1 or not isinstance(statement_list[0], exp.Select):
        raise ValueError("expected one PostgreSQL SELECT statement")
    joins = list(statement_list[0].find_all(exp.Join))
    missing = [
        position for position, join in enumerate(joins, 1)
        if join.args.get("on") is None and not join.args.get("using")
    ]
    return {"version": __version__, "joins": len(joins), "without_on_or_using": missing}


if __name__ == "__main__":
    try:
        print(json.dumps(review(sys.stdin.read())))
    except (ParseError, ValueError, RecursionError):
        print(json.dumps({"status": "unavailable", "reason": "expected one parseable PostgreSQL SELECT"}))
        raise SystemExit(2) from None
