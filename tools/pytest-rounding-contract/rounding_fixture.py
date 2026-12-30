"""Fixed in-tree tests. The adapter supplies only reviewed JSON data."""

from decimal import Decimal, ROUND_HALF_EVEN, ROUND_HALF_UP
import json
from pathlib import Path

import pytest


CASES = json.loads(Path(__file__).with_name("cases.json").read_text(encoding="utf-8"))
MODES = {"half-even": ROUND_HALF_EVEN, "half-up": ROUND_HALF_UP}


@pytest.mark.parametrize("case", CASES, ids=[f"case-{n}" for n in range(1, len(CASES) + 1)])
def test_rounding(case):
    value = Decimal(case["input"]).quantize(Decimal("0.01"), rounding=MODES[case["mode"]])
    assert str(value) == case["expected"]
