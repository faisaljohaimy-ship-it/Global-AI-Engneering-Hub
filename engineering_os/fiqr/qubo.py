"""QUBO formulation of the engine-assignment problem.

Variables exist only for eligible (item, engine) pairs, so authorisation is never a
penalty: an unauthorised pair cannot be expressed. One-hot, separation and quota
are encoded as penalties with one weight `penalty`. With the default weight,
larger than the objective's whole range over all bit vectors, every bit vector
that breaks one of them costs more than every one that keeps them, so the QUBO's
minimum is the constrained optimum. The budget is not encoded. It is checked,
with every other rule, by `problem.evaluate` on each decoded sample.

The QUBO's coefficients are floats. `Formulation.exact_energies` gives every bit
vector's energy in exact arithmetic, with the problem's numbers and the penalty each
read as the decimal it prints as, the rule `problem` uses for money.
"""

import decimal
import itertools
import math
import numbers

from engineering_os.fiqr.contract import exact_money
from engineering_os.fiqr.problem import ProblemError, evaluate

MAX_BRUTE_BITS = 22
# The largest sum of the QUBO's coefficient magnitudes. Energies, their differences and QAOA's
# phases stay far inside the float range below it.
MAX_WEIGHT = 1e300


class QUBO:
    """E(x) = offset + sum(linear[i] x_i) + sum(quadratic[i, j] x_i x_j), i < j, x in {0, 1}."""

    def __init__(self, labels, zero=0.0):
        self.labels = list(labels)
        self.n = len(self.labels)
        self.zero = zero
        self.linear = [zero] * self.n
        self.quadratic = {}
        self.offset = zero

    def add(self, i, j, value):
        if i == j:
            self.linear[i] += value
        else:
            key = (i, j) if i < j else (j, i)
            self.quadratic[key] = self.quadratic.get(key, self.zero) + value

    def prune(self):
        self.quadratic = {key: value for key, value in self.quadratic.items() if value != 0.0}
        return self

    def neighbours(self):
        table = [[] for _ in range(self.n)]
        for (i, j), value in self.quadratic.items():
            table[i].append((j, value))
            table[j].append((i, value))
        return table

    def energy(self, bits):
        total = self.offset + math.fsum(self.linear[i] for i in range(self.n) if bits[i])
        return total + math.fsum(value for (i, j), value in self.quadratic.items() if bits[i] and bits[j])

    def scale(self):
        """Sum of absolute coefficients: the normalisation used for QAOA phases."""
        return math.fsum(abs(v) for v in self.linear) + math.fsum(abs(v) for v in self.quadratic.values())

    def ising(self):
        """(h, J, offset) with x_i = (1 - s_i) / 2, so bit 1 is spin -1 (a qubit's |1>)."""
        h = [-value / 2.0 for value in self.linear]
        J = {}
        offset = self.offset + math.fsum(self.linear) / 2.0
        for (i, j), value in self.quadratic.items():
            J[(i, j)] = value / 4.0
            h[i] -= value / 4.0
            h[j] -= value / 4.0
            offset += value / 4.0
        return h, J, offset

    def to_json(self):
        return {"labels": self.labels, "linear": self.linear,
                "quadratic": [[i, j, v] for (i, j), v in sorted(self.quadratic.items())], "offset": self.offset}


def _slack_weights(capacity):
    """Binary weights whose subset sums are exactly 0..capacity."""
    weights, total, power = [], 0, 1
    while total + power <= capacity:
        weights.append(power)
        total += power
        power *= 2
    if total < capacity:
        weights.append(capacity - total)
    return weights


def safe_penalty(problem):
    """A penalty weight larger than the objective's range over every bit vector."""
    linear = math.fsum(abs(value) for value in problem.cost.values())
    load = problem.load_weight * sum(len([i for i in problem.items if (i, e) in problem.cost]) ** 2 for e in problem.engines)
    return linear + load + 1.0


PENALTY_RANGE = "penalty must be a positive finite number within the float range"


class Formulation:
    """A problem's QUBO and the map between its bits and assignments."""

    def __init__(self, problem, penalty=None):
        self.problem = problem
        self.pairs = problem.pairs()
        self.index = {pair: k for k, pair in enumerate(self.pairs)}
        self.safe = safe_penalty(problem)
        # Verification of ed80f0c (SOL-R12-4): float() read a str such as "2.5", and True, as a
        # penalty, and raised a bare ValueError or TypeError for other values.
        if penalty is not None and (isinstance(penalty, bool)
                                    or not isinstance(penalty, (numbers.Real, decimal.Decimal))):
            raise ProblemError(PENALTY_RANGE)
        try:
            self.penalty = self.safe if penalty is None else float(penalty)
        except (OverflowError, ValueError):
            # Verification of 5e86870 (SOL-R10-1): an integer or Fraction past the float range
            # raised OverflowError here, as a float near the limit once did in the solvers.
            # Verification of 79a47a0 (SOL-R11-2): such a value is positive and finite, so the
            # message names the float range, which it and a Fraction that rounds to 0.0 fall outside.
            # Verification of 63d89e4 (SOLR13-2): Decimal('sNaN') raised a bare ValueError here.
            raise ProblemError(PENALTY_RANGE) from None
        if not math.isfinite(self.penalty) or self.penalty <= 0:
            raise ProblemError(PENALTY_RANGE)
        labels = [f"x[{item},{engine}]" for item, engine in self.pairs]
        self.slack = {}
        for engine in problem.engines:
            members = [self.index[(item, engine)] for item in problem.items if (item, engine) in self.index]
            limit = problem.capacity.get(engine)
            if limit is not None and len(members) > limit:
                weights = _slack_weights(limit)
                self.slack[engine] = list(range(len(labels), len(labels) + len(weights)))
                labels += [f"s[{engine},{k}]" for k in range(len(weights))]
        self.qubo = QUBO(labels)
        self._build(self.qubo, self.problem.cost, self.problem.load_weight, self.penalty)
        # Verification of 4b29f85: a finite penalty near the float limit (1e308) made coefficients
        # infinite, and QAOA and the annealers raised OverflowError instead of refusing it.
        q = self.qubo
        weight = sum(abs(value) for value in (q.offset, *q.linear, *q.quadratic.values()))
        if not weight <= MAX_WEIGHT:
            raise ProblemError(f"penalty {self.penalty!r} makes the QUBO's coefficients sum past {MAX_WEIGHT:g}")

    def _build(self, q, cost, load_weight, lam):
        """Add every term to `q`, in floats for `self.qubo` or in integers for `exact_energies`."""
        problem = self.problem
        for (item, engine), k in self.index.items():
            q.add(k, k, cost[(item, engine)])
        if load_weight:
            for engine in problem.engines:
                members = [self.index[(i, engine)] for i in problem.items if (i, engine) in self.index]
                for a in members:
                    q.add(a, a, load_weight)
                for a, b in itertools.combinations(members, 2):
                    q.add(a, b, 2 * load_weight)
        for item in problem.items:
            members = [self.index[(item, e)] for e in problem.engines if (item, e) in self.index]
            for a in members:
                q.add(a, a, -lam)
            for a, b in itertools.combinations(members, 2):
                q.add(a, b, 2 * lam)
            q.offset += lam
        for left, right in problem.separate:
            for engine in problem.engines:
                if (left, engine) in self.index and (right, engine) in self.index:
                    q.add(self.index[(left, engine)], self.index[(right, engine)], lam)
        for engine, slack in self.slack.items():
            limit = problem.capacity[engine]
            terms = [(self.index[(i, engine)], 1) for i in problem.items if (i, engine) in self.index]
            terms += list(zip(slack, _slack_weights(limit)))
            for t, a in terms:
                q.add(t, t, lam * (a * a - 2 * limit * a))
            for (t, a), (u, b) in itertools.combinations(terms, 2):
                q.add(t, u, 2 * lam * a * b)
            q.offset += lam * limit * limit
        q.prune()

    def exact_energies(self):
        """Every bit vector's energy in exact arithmetic: `(units, denominator)`.

        `units[k]` over `denominator` is the energy of the bits of k (bit q is `(k >> q) & 1`),
        with the problem's numbers and the penalty each read as the decimal it prints as.
        Verification of 8daa53f: the float QUBO rounds its coefficients and its sums, so a
        tolerance could not both keep a decimal tie (0.1 + 0.2 against 0.3 + 0.0) and split
        energies 1e-14 apart. Exact energies need no tolerance.
        """
        if self.qubo.n > MAX_BRUTE_BITS:
            raise ProblemError(f"{self.qubo.n} bits exceed the brute-force limit {MAX_BRUTE_BITS}")
        exact, lam = self.problem.exact, exact_money(self.penalty)
        denominator = math.lcm(exact.denominator, lam.denominator)
        scale = denominator // exact.denominator
        q = QUBO(self.qubo.labels, zero=0)
        self._build(q, {pair: scale * units for pair, units in exact.cost.items()}, scale * exact.load_weight,
                    lam.numerator * (denominator // lam.denominator))
        units = []
        for number in range(1 << q.n):
            total = q.offset + sum(q.linear[i] for i in range(q.n) if number >> i & 1)
            units.append(total + sum(value for (i, j), value in q.quadratic.items() if number >> i & number >> j & 1))
        return units, denominator

    def encode(self, assignment):
        """Bits of an assignment, with the slack that makes each quota term zero where it can."""
        bits = [0] * self.qubo.n
        for item, engine in assignment.items():
            bits[self.index[(item, engine)]] = 1
        for engine, slack in self.slack.items():
            used = sum(1 for item in self.problem.items if assignment.get(item) == engine)
            rest = self.problem.capacity[engine] - used
            for position, weight in sorted(zip(slack, _slack_weights(self.problem.capacity[engine])), key=lambda p: -p[1]):
                if rest >= weight:
                    bits[position] = 1
                    rest -= weight
        return bits

    def decode(self, bits):
        """`(assignment or None, reason)`. Only the one-hot structure is read here."""
        assignment = {}
        for item in self.problem.items:
            chosen = [engine for engine in self.problem.engines
                      if (item, engine) in self.index and bits[self.index[(item, engine)]]]
            if len(chosen) != 1:
                return None, f"{item} has {len(chosen)} engines"
            assignment[item] = chosen[0]
        return assignment, "one-hot"

    def judge(self, bits):
        """Decode and validate one sample: `{"assignment", "feasible", "objective", "violations", "energy"}`."""
        assignment, reason = self.decode(bits)
        energy = self.qubo.energy(bits)
        if assignment is None:
            return {"assignment": None, "feasible": False, "objective": None, "violations": [reason], "energy": energy}
        verdict = evaluate(self.problem, assignment)
        return {"assignment": assignment, "feasible": verdict["feasible"], "objective": verdict["objective"],
                "violations": verdict["violations"], "energy": energy}

    def describe(self):
        return {"variables": self.qubo.n, "pairVariables": len(self.pairs),
                "slackVariables": sum(len(s) for s in self.slack.values()),
                "quadraticTerms": len(self.qubo.quadratic), "penalty": self.penalty,
                "safePenalty": self.safe, "penaltyIsSafe": self.penalty >= self.safe,
                "budgetEncoded": False}


def brute_minimum(qubo):
    """Every bit vector's energy, for checking small formulations: `(bits, energy)` of the minimum."""
    if qubo.n > MAX_BRUTE_BITS:
        raise ProblemError(f"{qubo.n} bits exceed the brute-force limit {MAX_BRUTE_BITS}")
    best_bits, best = None, None
    for number in range(1 << qubo.n):
        bits = [(number >> k) & 1 for k in range(qubo.n)]
        value = qubo.energy(bits)
        if best is None or value < best - 1e-12:
            best_bits, best = bits, value
    return best_bits, best
