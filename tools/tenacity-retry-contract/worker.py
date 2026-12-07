"""Run only the review's fixed synthetic retry scenarios."""

import json
from pathlib import Path
import sys


class TransientFailure(Exception):
    """Synthetic failure covered by the retry policy."""


class PermanentFailure(Exception):
    """Synthetic failure outside the retry policy."""


EXPECTED = {
    "recover": ("ready", [250, 500]),
    "exhaust": ("retry-budget-exhausted", [250, 500, 750]),
    "permanent": ("permanent-error-propagated", []),
}


def run(scenario, expected):
    from tenacity import Retrying, RetryError, retry_if_exception_type, stop_after_attempt, wait_exponential
    from tenacity._version import __version__

    attempts = []
    scheduled_delays_ms = []

    def operation():
        attempts.append(len(attempts) + 1)
        if scenario == "permanent":
            raise PermanentFailure()
        if scenario == "exhaust" or len(attempts) <= 2:
            raise TransientFailure()
        return "ready"

    def record_delay(value):
        scheduled_delays_ms.append(round(float(value) * 1000))

    retry = Retrying(
        retry=retry_if_exception_type(TransientFailure),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=0.25, max=0.75),
        sleep=record_delay,
    )
    try:
        outcome = retry(operation)
    except RetryError as error:
        if not isinstance(error.last_attempt.exception(), TransientFailure):
            raise
        outcome = "retry-budget-exhausted"
    except PermanentFailure:
        outcome = "permanent-error-propagated"

    matched = len(attempts) == expected and (outcome, scheduled_delays_ms) == EXPECTED[scenario]
    return (0 if matched else 1), {
        "status": "matched" if matched else "retry-contract-mismatch",
        "scenario": scenario,
        "version": __version__,
        "attempts": attempts,
        "scheduled_delays_ms": scheduled_delays_ms,
        "outcome": outcome,
        "network_interfaces": ["lo"],
    }


if __name__ == "__main__":
    interfaces = [line.split(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:]]
    if interfaces != ["lo"]:
        raise SystemExit(2)
    _, wheel, scenario, expected = sys.argv
    if scenario not in EXPECTED:
        raise SystemExit(2)
    sys.path.append(wheel)
    code, report = run(scenario, int(expected))
    print(json.dumps(report, sort_keys=True))
    raise SystemExit(code)
