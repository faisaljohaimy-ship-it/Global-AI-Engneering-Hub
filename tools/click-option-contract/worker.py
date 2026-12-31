"""Invoke one fixed Click command with reviewed fixture argument tuples."""

from importlib.metadata import version
import json
from pathlib import Path
import sys


FIXTURES = {
    "defaults": (),
    "typed": ("--count", "4", "--mode", "wide", "--verbose", "--tag", "alpha", "--tag", "beta"),
    "explicit-off": ("--no-verbose", "--tag", "عينة"),
    "lower-bound": ("--count", "1"),
    "upper-bound": ("--count", "8"),
    "range-error": ("--count", "9"),
    "integer-error": ("--count", "two"),
    "choice-error": ("--mode", "unknown"),
    "missing-value": ("--count",),
}
ERRORS = {
    "range-error": ("Invalid value for '--count'", "not in the range"),
    "integer-error": ("Invalid value for '--count'", "is not a valid integer"),
    "choice-error": ("Invalid value for '--mode'", "is not one of"),
    "missing-value": ("Option '--count' requires an argument",),
}


def unique_members(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate fixture field")
        result[key] = value
    return result


def expected_contract(value):
    if not isinstance(value, dict) or set(value) != {"fixture", "expected"}:
        raise ValueError("Expected only fixture and expected fields")
    fixture, expected = value["fixture"], value["expected"]
    if not isinstance(fixture, str) or fixture not in FIXTURES:
        raise ValueError("Unknown approved fixture")
    if not isinstance(expected, dict) or type(expected.get("click_exit")) is not int:
        raise ValueError("Expected a typed Click verdict")
    if expected["click_exit"] == 0:
        tags = expected.get("tags")
        if (
            set(expected) != {"click_exit", "count", "mode", "verbose", "tags"}
            or type(expected["count"]) is not int or not 1 <= expected["count"] <= 8
            or expected["mode"] not in ("compact", "wide") or type(expected["verbose"]) is not bool
            or not isinstance(tags, list) or len(tags) > 2
            or any(tag not in ("alpha", "beta", "عينة") for tag in tags)
        ):
            raise ValueError("Invalid expected parsed options")
    elif expected["click_exit"] != 2 or set(expected) != {"click_exit", "diagnostic"} or expected["diagnostic"] not in ERRORS:
        raise ValueError("Unknown expected usage error")
    return fixture, expected


def invoke(fixture):
    import click
    from click.testing import CliRunner

    @click.command()
    @click.option("--count", type=click.IntRange(1, 8), default=2)
    @click.option("--mode", type=click.Choice(("compact", "wide")), default="compact")
    @click.option("--verbose/--no-verbose", default=False)
    @click.option("--tag", multiple=True)
    def command(count, mode, verbose, tag):
        click.echo(json.dumps({
            "click_exit": 0, "count": count, "mode": mode, "verbose": verbose, "tags": tag,
        }, ensure_ascii=False))

    result = CliRunner().invoke(command, FIXTURES[fixture], prog_name="fixture")
    if result.exit_code == 0:
        return json.loads(result.stdout)
    if result.exit_code == 2 and fixture in ERRORS and all(marker in result.output for marker in ("Error:", *ERRORS[fixture])):
        return {"click_exit": 2, "diagnostic": fixture}
    raise ValueError("Click returned an unexpected exit or diagnostic")


def main():
    sys.path.insert(0, "/fixture/click-8.5.1-py3-none-any.whl")
    try:
        interfaces = {line.split(":", 1)[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:]}
        if interfaces != {"lo"} or str(Path("/proc/self/ns/net").stat().st_ino) == sys.argv[1]:
            raise ValueError("Expected a private loopback-only namespace")
        fixture, expected = expected_contract(json.load(sys.stdin, object_pairs_hook=unique_members))
        observed = invoke(fixture)
        matched = observed == expected
        code = 0 if matched else 1
        report = {"status": "matched" if matched else "option-contract-mismatch",
                  "version": version("click"), "fixture": fixture, "observed": observed,
                  "network_interfaces": sorted(interfaces), "network_namespace_isolated": True}
    except (OSError, ValueError, RecursionError, TypeError) as exc:
        code, report = 2, {"status": "refused", "reason": str(exc)}
    print(json.dumps(report, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
