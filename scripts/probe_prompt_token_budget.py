"""Run the pinned tokenizer against two budget outcomes and an invalid input."""

import argparse
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
TEXT = "مرحبا بالعالم, hello world!\n".encode()


def probe(ranks):
    base = [sys.executable, "-I", "-B", ROOT / "tools/openai-token-budget/count.py"]
    results = {}
    for budget, expected in ((8, 0), (7, 1)):
        run = subprocess.run([*base, "--ranks", ranks, "--max-tokens", str(budget)], input=TEXT,
                             capture_output=True, timeout=8, check=False)
        result = json.loads(run.stdout)
        if (run.returncode, result["tokens"], result["within_budget"]) != (expected, 8, expected == 0):
            raise ValueError("unexpected token count or budget decision")
        results[f"limit-{budget}"] = {"exit": run.returncode, **result}
    invalid = subprocess.run([*base, "--ranks", ranks, "--max-tokens", "8"], input=b"\xff",
                             capture_output=True, timeout=8, check=False)
    if invalid.returncode != 2 or b"expected UTF-8 input" not in invalid.stderr:
        raise ValueError("non-UTF-8 input was not rejected")
    return {"status": "passed", "fixture": "Arabic and English public synthetic text",
            "cases": {**results, "invalid-utf8": {"exit": invalid.returncode}}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ranks", type=Path)
    args = parser.parse_args()
    print(json.dumps(probe(args.ranks), indent=2, sort_keys=True))
