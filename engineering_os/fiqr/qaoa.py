"""QAOA on a noiseless statevector simulated on this CPU.

This module runs no quantum hardware. To build the cost operator it computes the
energy of all 2**n bit strings, which is itself an exhaustive search. The result
is therefore a research artifact for studying the circuit (depth, angles, shot
statistics, ground-state probability). It is not a faster solver, and no speedup
or quantum advantage follows from it.

Conventions: |1> is spin -1, the cost unitary is exp(-i gamma C / S), where S is
the sum of the QUBO's absolute coefficients, and the mixer is exp(-i beta sum X).
"""

import cmath
import math
import random

from engineering_os.fiqr.qubo import Formulation
from engineering_os.fiqr.solvers import NOT_ONE_HOT, _positive, _result

MAX_QUBITS = 16
DEFAULT_QUBITS = 12


def nelder_mead(function, start, step=0.3, max_evals=200, tolerance=1e-7):
    """A plain Nelder-Mead minimiser: `(point, value, evaluations)`."""
    dimension = len(start)
    simplex = [list(start)]
    for k in range(dimension):
        point = list(start)
        point[k] += step
        simplex.append(point)
    values = [function(point) for point in simplex]
    evaluations = len(simplex)
    while evaluations < max_evals:
        order = sorted(range(len(simplex)), key=lambda index: values[index])
        simplex = [simplex[index] for index in order]
        values = [values[index] for index in order]
        if abs(values[-1] - values[0]) <= tolerance:
            break
        centroid = [sum(point[k] for point in simplex[:-1]) / dimension for k in range(dimension)]
        worst = simplex[-1]
        reflected = [c + (c - w) for c, w in zip(centroid, worst)]
        value = function(reflected)
        evaluations += 1
        if value < values[0]:
            expanded = [c + 2.0 * (c - w) for c, w in zip(centroid, worst)]
            expanded_value = function(expanded)
            evaluations += 1
            simplex[-1], values[-1] = (expanded, expanded_value) if expanded_value < value else (reflected, value)
        elif value < values[-2]:
            simplex[-1], values[-1] = reflected, value
        else:
            contracted = [c + 0.5 * (w - c) for c, w in zip(centroid, worst)]
            contracted_value = function(contracted)
            evaluations += 1
            if contracted_value < values[-1]:
                simplex[-1], values[-1] = contracted, contracted_value
            else:
                best = simplex[0]
                simplex = [best] + [[b + 0.5 * (p - b) for b, p in zip(best, point)] for point in simplex[1:]]
                values = [values[0]] + [function(point) for point in simplex[1:]]
                evaluations += dimension
    index = min(range(len(simplex)), key=lambda i: values[i])
    return simplex[index], values[index], evaluations


def circuit_counts(qubo, depth):
    """Gate counts and a logical-depth estimate for the QAOA circuit of `qubo`.

    The estimate assumes all-to-all connectivity and counts each ZZ rotation as
    CX-RZ-CX. Transpiling for real hardware adds routing and changes these numbers.
    """
    h, J, _ = qubo.ising()
    n = qubo.n
    singles = sum(1 for value in h if abs(value) > 1e-15)
    pairs = [key for key, value in J.items() if abs(value) > 1e-15]
    colours = {}
    used = {}
    for i, j in sorted(pairs):
        taken = used.get(i, set()) | used.get(j, set())
        colour = 0
        while colour in taken:
            colour += 1
        colours[(i, j)] = colour
        used.setdefault(i, set()).add(colour)
        used.setdefault(j, set()).add(colour)
    layers = (max(colours.values()) + 1) if colours else 0
    return {"qubits": n, "depthP": depth, "h": n, "rz": depth * (singles + len(pairs)),
            "cx": depth * 2 * len(pairs), "rx": depth * n, "measure": n,
            "zzTerms": len(pairs), "zTerms": singles,
            "logicalDepthEstimate": 1 + depth * (3 * layers + (1 if singles else 0) + 1) + 1,
            "connectivity": "all-to-all assumed; no routing or transpilation"}


class _Simulator:
    def __init__(self, energies, scale):
        self.n = (len(energies) - 1).bit_length()
        self.size = len(energies)
        self.diag = [value / scale for value in energies]
        self.order = sorted(range(self.size), key=lambda k: energies[k])

    def state(self, gammas, betas):
        amplitude = 1.0 / math.sqrt(self.size)
        amps = [complex(amplitude, 0.0)] * self.size
        for gamma, beta in zip(gammas, betas):
            amps = [a * cmath.exp(-1j * gamma * d) for a, d in zip(amps, self.diag)]
            c, s = math.cos(beta), -1j * math.sin(beta)
            for qubit in range(self.n):
                bit = 1 << qubit
                for k in range(self.size):
                    if k & bit:
                        continue
                    a, b = amps[k], amps[k | bit]
                    amps[k], amps[k | bit] = c * a + s * b, s * a + c * b
        return [abs(a) ** 2 for a in amps]

    def expectation(self, probabilities, cvar):
        if cvar is None:
            return math.fsum(p * d for p, d in zip(probabilities, self.diag))
        remaining, total = cvar, 0.0
        for k in self.order:
            take = min(probabilities[k], remaining)
            total += take * self.diag[k]
            remaining -= take
            if remaining <= 1e-15:
                break
        return total / cvar


def solve_qaoa(problem, seed=0, depth=1, shots=1024, restarts=3, cvar=None, max_evals=200,
               max_qubits=DEFAULT_QUBITS, penalty=None):
    """Optimise QAOA angles on the simulator, then sample `shots` bit strings and judge each.

    `cvar`, if given in (0, 1], optimises the mean of the lowest `cvar` probability
    mass instead of the full expectation. The first restart starts from a linear
    ramp of angles; the others start from seeded random angles.
    """
    # Verification of d1cad33 (SOLR14-04, SOLR14-05): these checks ran after the return for a problem
    # past the qubit limit, so that refusal echoed restarts of 0 or NaN, which JSON cannot hold, and
    # max_evals and max_qubits were never checked (None raised TypeError). All run first now.
    if cvar is not None and not (isinstance(cvar, float) and 0 < cvar <= 1):
        raise ValueError("cvar must be a float in (0, 1]")
    if type(depth) is not int or not 1 <= depth <= 8 or type(shots) is not int or not 1 <= shots <= 1_000_000:
        raise ValueError("depth must be 1..8 and shots 1..1000000")
    # Verification of 63d89e4 (SOLR13-4): no restarts left no angles and raised TypeError.
    _positive("restarts", restarts)
    _positive("max_evals", max_evals)
    _positive("max_qubits", max_qubits)
    form = Formulation(problem, penalty)
    n = form.qubo.n
    params = {"depthP": depth, "shots": shots, "restarts": restarts, "cvar": cvar,
              "maxEvaluations": max_evals, "optimizer": "nelder-mead", "backend": "statevector-cpu-noiseless"}
    if n > min(max_qubits, MAX_QUBITS):
        result = _result("qaoa-simulated", "quantum-simulation", problem, [], seed, params,
                         {"qubo": form.describe(), "refused": f"{n} qubits exceed the limit {min(max_qubits, MAX_QUBITS)}"})
        result["status"] = "refused"
        return result
    energies = [form.qubo.energy([(k >> q) & 1 for q in range(n)]) for k in range(1 << n)]
    scale = form.qubo.scale() or 1.0
    sim = _Simulator(energies, scale)
    rng = random.Random(seed)

    def cost(point):
        return sim.expectation(sim.state(point[:depth], point[depth:]), cvar)

    trace, best_point, best_value, evaluations = [], None, math.inf, 0
    for restart in range(restarts):
        if restart == 0:
            start = [0.4 * (k + 1) / depth for k in range(depth)] + [0.4 * (1 - k / depth) for k in range(depth)]
        else:
            start = [rng.uniform(0, math.pi) for _ in range(depth)] + [rng.uniform(0, math.pi / 2) for _ in range(depth)]
        point, value, used = nelder_mead(cost, start, max_evals=max_evals)
        evaluations += used
        trace.append({"restart": restart, "value": value, "evaluations": used})
        if value < best_value:
            best_point, best_value = point, value
    probabilities = sim.state(best_point[:depth], best_point[depth:])
    # Verification of 5ab95bb: an absolute 1e-9 merged every state into the ground states once
    # costs were near 1e-12. Verification of 8daa53f: a tolerance relative to the QUBO still merged
    # states 1e-14 apart, because the penalty sets its floor, and without one floats split decimal
    # ties. The ground states are the bit vectors of least exact energy.
    exact, _ = form.exact_energies()
    ground = min(exact)
    ground_states = [k for k, e in enumerate(exact) if e == ground]
    ground_probability = math.fsum(probabilities[k] for k in ground_states)
    # The budget is not in the QUBO, so its minimum can break the budget: say whether it does.
    ground_feasible = all(form.judge([(k >> q) & 1 for q in range(n)])["feasible"] for k in ground_states)
    draws = rng.choices(range(1 << n), weights=probabilities, k=shots)
    counts = {}
    for draw in draws:
        counts[draw] = counts.get(draw, 0) + 1
    candidates, weights, feasible_shots = [], [], 0
    for k, count in sorted(counts.items()):
        bits = [(k >> q) & 1 for q in range(n)]
        judged = form.judge(bits)
        candidates.append(NOT_ONE_HOT if judged["assignment"] is None else judged["assignment"])
        weights.append(count)
        if judged["feasible"]:
            feasible_shots += count
    # Review of a50df05: each bit string is weighted by its shots, so `samples`, `feasibleSamples`
    # and `rejected` all count shots (`rejected` counted distinct strings before).
    result = _result("qaoa-simulated", "quantum-simulation", problem, candidates, seed, params, {
        "qubo": form.describe(),
        "circuit": circuit_counts(form.qubo, depth),
        "angles": {"gamma": best_point[:depth], "beta": best_point[depth:]},
        "bestExpectationScaled": best_value,
        "costScale": scale,
        "evaluations": evaluations,
        "restartTrace": trace,
        "groundStateProbability": ground_probability,
        "groundStates": len(ground_states),
        "groundStateFeasible": ground_feasible,
        "feasibleShotFraction": feasible_shots / shots,
        "distinctBitstrings": len(counts),
        "note": "Building the cost diagonal evaluated all 2**n bit strings; no speedup is implied.",
    }, weights=weights)
    return result
