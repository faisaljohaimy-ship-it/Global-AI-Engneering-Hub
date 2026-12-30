"""Verify Node's fixed test driver catches transition and input-mutation regressions."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


HEALTHY = """export default function reducer(state, action) {
  if (action.type === 'select') return { ...state, active: action.id };
  if (action.type === 'clear') return { ...state, active: null };
  return state;
}
"""
VECTORS = [
    {"state": {"active": None}, "action": {"type": "select", "id": "row-a"}, "expected": {"active": "row-a"}},
    {"state": {"active": "row-a"}, "action": {"type": "clear"}, "expected": {"active": None}},
]


def main():
    binary = sys.argv[1]
    tool = Path(__file__).resolve().parents[1] / "tools/node-reducer-contract/check.py"
    fixtures = {
        "healthy": (HEALTHY, 0, 2),
        "invalid_clear": (HEALTHY.replace("{ ...state, active: null }", "state"), 1, 1),
        "mutating_select": (HEALTHY.replace(
            "return { ...state, active: action.id };",
            "{ state.active = action.id; return state; }",
        ), 1, 1),
    }

    invalid_vectors = {
        "duplicate_key": (
            '[{"state":{},"action":{},"expected":{"n":1,"n":2}}]',
            "duplicate JSON object key",
        ),
        "unsafe_integer": (
            '[{"state":{"n":9007199254740992},"action":{},"expected":{"n":9007199254740993}}]',
            "JSON integer exceeds the JavaScript safe range",
        ),
        "unsafe_integral_decimal": (
            '[{"state":{"n":1e16},"action":{},"expected":{"n":1e16}}]',
            "JSON integer exceeds the JavaScript safe range",
        ),
        "nonfinite_constant": (
            '[{"state":{"n":NaN},"action":{},"expected":{"n":Infinity}}]',
            "JSON numbers must be finite",
        ),
        "positive_infinity": (
            '[{"state":{"n":Infinity},"action":{},"expected":{"n":0}}]',
            "JSON numbers must be finite",
        ),
        "negative_infinity": (
            '[{"state":{"n":-Infinity},"action":{},"expected":{"n":0}}]',
            "JSON numbers must be finite",
        ),
        "unrepresentable_exponent": (
            '[{"state":{"n":1e-999999999999999999999},"action":{},"expected":{"n":0}}]',
            "JSON decimal does not round-trip through a JavaScript number",
        ),
        "nonfinite_decimal": (
            '[{"state":{"n":1e309},"action":{},"expected":{"n":1e309}}]',
            "JSON numbers must be finite",
        ),
        "rounded_decimal": (
            '[{"state":{"n":0.1},"action":{},"expected":{"n":0.10000000000000001}}]',
            "JSON decimal does not round-trip through a JavaScript number",
        ),
    }
    safe_vectors = (
        '[{"state":{"active":"row-a","score":0.1,"max":9007199254740991,"zero":-0},'
        '"action":{"type":"select","id":"row-b"},'
        '"expected":{"active":"row-b","score":0.1,"max":9007199254740991,"zero":-0.0}}]'
    )
    results = {}
    with TemporaryDirectory(prefix="f1-node-contract-") as name:
        root = Path(name)
        (root / "package.json").write_text(
            '{"scripts":{"pretest":"node does-not-exist.js","test":"node does-not-exist.js"}}',
            encoding="utf-8",
        )
        def run(source, vectors):
            (root / "reducer.mjs").write_text(source, encoding="utf-8")
            (root / "cases.json").write_text(vectors, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(tool), "--binary", binary, "--workspace", name,
                 "--module", "reducer.mjs", "--cases", "cases.json"],
                capture_output=True, text=True, check=False, timeout=25,
            )
            return result.returncode, json.loads(result.stdout)

        for key, (source, expected_exit, expected_pass) in fixtures.items():
            code, proof = run(source, json.dumps(VECTORS))
            assert code == expected_exit, proof
            assert proof["tests"] == 2 and proof["passed"] == expected_pass, proof
            results[key] = {"exit": code, **proof}
        code, proof = run(HEALTHY, safe_vectors)
        assert code == 0 and proof["tests"] == 1 and proof["passed"] == 1, proof
        results["safe_numeric_inputs"] = {"exit": code, **proof}
        for key, (vectors, reason) in invalid_vectors.items():
            code, proof = run(HEALTHY, vectors)
            assert code == 2, proof
            assert proof == {"status": "unavailable", "reason": reason}, proof
            results[key] = {"exit": code, **proof}
    print(json.dumps({"status": "passed", "test_runtime": "node:test", "package_scripts_loaded": False,
                      "cases": results}, indent=2))


if __name__ == "__main__":
    main()
