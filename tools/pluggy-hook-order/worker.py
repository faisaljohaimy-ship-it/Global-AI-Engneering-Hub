"""Invoke only three fixed in-memory hook implementations in a fresh registry."""

from importlib.metadata import version
import json
from pathlib import Path
import sys


HOOKS = frozenset({"early", "ordinary", "late"})


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate hook contract member")
        result[key] = value
    return result


def check_contract(request):
    if not isinstance(request, dict) or set(request) != {"registration", "remove", "expected"}:
        raise ValueError("Expected selected fixture hook identifiers and an order")
    order, remove, expected = request["registration"], request["remove"], request["expected"]
    for sequence in (order, expected):
        if (
            not isinstance(sequence, list) or len(sequence) > len(HOOKS)
            or any(not isinstance(name, str) or name not in HOOKS for name in sequence)
            or len(set(sequence)) != len(sequence)
        ):
            raise ValueError("Expected unique fixed fixture hook identifiers")
    if remove is not None and (not isinstance(remove, str) or remove not in order):
        raise ValueError("Expected a registered fixture hook to remove")
    return order, remove, expected


def collect(order, remove):
    import pluggy

    spec = pluggy.HookspecMarker("f1fixture")
    impl = pluggy.HookimplMarker("f1fixture")

    class Contract:
        @spec
        def collect(self):
            """Return one fixed name from each registered implementation."""

    class Early:
        @impl(tryfirst=True)
        def collect(self):
            return "early"

    class Ordinary:
        @impl
        def collect(self):
            return "ordinary"

    class Late:
        @impl(trylast=True)
        def collect(self):
            return "late"

    manager = pluggy.PluginManager("f1fixture")
    manager.add_hookspecs(Contract)
    implementations = {"early": Early(), "ordinary": Ordinary(), "late": Late()}
    for name in order:
        manager.register(implementations[name], name=name)
    before = manager.hook.collect()
    if remove is not None:
        manager.unregister(name=remove)
    after = manager.hook.collect()
    return before, after


def main():
    sys.path.insert(0, str(Path.cwd() / sys.argv[1]))
    try:
        request = json.loads(Path("request.json").read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        order, remove, expected = check_contract(request)
        before, observed = collect(order, remove)
        matches = observed == expected
        code = 0 if matches else 1
        report = {"status":"matched" if matches else "hook-order-mismatch", "version":version("pluggy"),
                  "before_remove":before, "observed":observed}
    except (ValueError, RecursionError) as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
