import importlib.util
import itertools
import math
import random
import unittest
from unittest import mock

from engineering_os.fiqr import portfolio, qaoa, schedule, solvers
from engineering_os.fiqr import problem as P
from engineering_os.fiqr.qubo import Formulation, _slack_weights, brute_minimum

HAS_ORTOOLS = importlib.util.find_spec("ortools") is not None


def every_assignment(problem):
    for combination in itertools.product(*[problem.eligible(item) for item in problem.items]):
        yield dict(zip(problem.items, combination))


class ProblemTests(unittest.TestCase):
    def small(self, **changes):
        values = dict(items=("a", "b", "c"), engines=("x", "y"),
                      cost={("a", "x"): 1.0, ("a", "y"): 2.0, ("b", "x"): 1.0, ("b", "y"): 3.0, ("c", "y"): 1.0},
                      spend={("a", "x"): 0.5, ("a", "y"): 0.1, ("b", "x"): 0.5, ("b", "y"): 0.1, ("c", "y"): 0.1},
                      capacity={"x": 1}, separate=(("a", "b"),), budget=1.0, load_weight=0.0)
        values.update(changes)
        return P.AssignmentProblem(**values)

    def test_definitions_are_checked(self):
        bad = {
            "unknown pair": {"cost": {("a", "z"): 1.0}},
            "item without engine": {"cost": {("a", "x"): 1.0}},
            "nan cost": {"cost": {("a", "x"): math.nan, ("b", "x"): 1.0, ("c", "y"): 1.0}},
            "capacity range": {"capacity": {"x": 9}},
            "boolean capacity": {"capacity": {"x": True}},
            "self separation": {"separate": (("a", "a"),)},
            "duplicate separation": {"separate": (("a", "b"), ("b", "a"))},
            "budget without spend": {"spend": {}, "budget": 1.0},
            "spend on ineligible pair": {"spend": {("c", "x"): 1.0}},
            "negative load": {"load_weight": -1},
            "duplicate items": {"items": ("a", "a", "c")},
        }
        for name, change in bad.items():
            with self.subTest(name):
                with self.assertRaises(P.ProblemError):
                    self.small(**change)

    def test_the_validator_names_every_violation(self):
        problem = self.small()
        cases = {
            "unassigned": ({"a": "x", "b": "y"}, "unassigned"),
            "unauthorised": ({"a": "x", "b": "y", "c": "x"}, "not authorised"),
            "quota": ({"a": "x", "b": "x", "c": "y"}, "quota"),
            "separation": ({"a": "y", "b": "y", "c": "y"}, "share"),
            "budget": ({"a": "x", "b": "y", "c": "y"}, None),
            "unknown": ({"a": "x", "b": "y", "c": "y", "zz": "x"}, "unknown"),
        }
        for name, (assignment, word) in cases.items():
            with self.subTest(name):
                verdict = P.evaluate(problem, assignment)
                if word:
                    self.assertFalse(verdict["feasible"])
                    self.assertTrue(any(word in v for v in verdict["violations"]), verdict)
        self.assertTrue(P.evaluate(problem, {"a": "x", "b": "y", "c": "y"})["feasible"])
        tight = self.small(budget=0.5)
        self.assertIn("budget", " ".join(P.evaluate(tight, {"a": "x", "b": "y", "c": "y"})["violations"]))
        self.assertFalse(P.evaluate(problem, None)["feasible"])

    def test_json_round_trip(self):
        problem = P.random_problem(4, items=5, engines=3, budget_ratio=1.5)
        self.assertEqual(P.AssignmentProblem.from_json(problem.to_json()), problem)
        with self.assertRaises(P.ProblemError):
            P.AssignmentProblem.from_json({"items": ["a"], "engines": ["x"], "cost": [["a", "x", 1], ["a", "x", 2]]})


class QuboTests(unittest.TestCase):
    def test_slack_weights_reach_exactly_zero_to_capacity(self):
        for capacity in range(0, 20):
            weights = _slack_weights(capacity)
            sums = {sum(w for w, on in zip(weights, bits) if on) for bits in itertools.product((0, 1), repeat=len(weights))}
            self.assertEqual(sums, set(range(capacity + 1)), capacity)

    def test_authorisation_is_structural(self):
        problem = P.random_problem(11, items=6, engines=3, eligibility=0.5)
        form = Formulation(problem)
        pairs = {tuple(label[2:-1].split(",")) for label in form.qubo.labels if label.startswith("x[")}
        self.assertEqual(pairs, set(problem.cost))

    def test_energy_equals_the_objective_and_the_minimum_is_the_optimum(self):
        for seed in range(15):
            problem = P.random_problem(seed, items=4, engines=2, separations=1, quota_slack=seed % 2)
            form = Formulation(problem)
            for assignment in every_assignment(problem):
                verdict = P.evaluate(problem, assignment)
                if verdict["feasible"]:
                    self.assertAlmostEqual(form.qubo.energy(form.encode(assignment)), verdict["objective"], places=9)
            _, optimum, _ = P.exhaustive(problem)
            bits, energy = brute_minimum(form.qubo)
            self.assertAlmostEqual(energy, optimum, places=9)
            judged = form.judge(bits)
            self.assertTrue(judged["feasible"])
            self.assertAlmostEqual(judged["objective"], optimum, places=9)

    def test_every_rule_breaking_bit_vector_costs_more_than_the_optimum(self):
        problem = P.random_problem(3, items=4, engines=2, separations=1, quota_slack=0)
        form = Formulation(problem)
        _, optimum, _ = P.exhaustive(problem)
        for number in range(1 << form.qubo.n):
            bits = [(number >> k) & 1 for k in range(form.qubo.n)]
            judged = form.judge(bits)
            if not judged["feasible"]:
                self.assertGreater(form.qubo.energy(bits), optimum, judged["violations"])

    def test_the_ising_form_has_the_same_energies(self):
        problem = P.random_problem(5, items=4, engines=2)
        form = Formulation(problem)
        h, J, offset = form.qubo.ising()
        rng = random.Random(1)
        for _ in range(50):
            bits = [rng.randint(0, 1) for _ in range(form.qubo.n)]
            spins = [1 - 2 * b for b in bits]
            ising = offset + sum(v * s for v, s in zip(h, spins)) + sum(v * spins[i] * spins[j] for (i, j), v in J.items())
            self.assertAlmostEqual(form.qubo.energy(bits), ising, places=9)

    def test_an_unsafe_penalty_is_reported(self):
        problem = P.random_problem(2, items=3, engines=2)
        self.assertTrue(Formulation(problem).describe()["penaltyIsSafe"])
        self.assertFalse(Formulation(problem, penalty=0.5).describe()["penaltyIsSafe"])
        self.assertFalse(Formulation(problem).describe()["budgetEncoded"])
        with self.assertRaises(P.ProblemError):
            Formulation(problem, penalty=math.inf)


class SolverTests(unittest.TestCase):
    def test_every_answer_is_valid_and_never_beats_the_proven_optimum(self):
        for seed in range(6):
            problem = P.random_problem(seed, items=5, engines=2, separations=1, budget_ratio=1.6)
            _, optimum, _ = P.exhaustive(problem)
            for name, function in solvers.SOLVERS.items():
                with self.subTest(seed=seed, solver=name):
                    result = function(problem, seed=seed)
                    if result["assignment"] is None:
                        self.assertIn(result["status"], ("infeasible", "no-feasible-sample"))
                        continue
                    verdict = P.evaluate(problem, result["assignment"])
                    self.assertTrue(verdict["feasible"])
                    self.assertAlmostEqual(verdict["objective"], result["objective"], places=9)
                    self.assertGreaterEqual(result["objective"], optimum - 1e-9)
                    if name == "exhaustive":
                        self.assertEqual(result["status"], "optimal")

    def test_seeds_make_runs_repeatable(self):
        problem = P.random_problem(8, items=5, engines=3)
        for name in ("simulated-annealing", "parallel-tempering", "simulated-quantum-annealing"):
            with self.subTest(name):
                self.assertEqual(solvers.SOLVERS[name](problem, seed=3), solvers.SOLVERS[name](problem, seed=3))

    def test_an_infeasible_problem_is_proved_infeasible_and_never_answered(self):
        problem = P.AssignmentProblem(items=("a", "b"), engines=("x",), cost={("a", "x"): 1.0, ("b", "x"): 1.0},
                                      capacity={"x": 1})
        self.assertEqual(solvers.solve_exhaustive(problem)["status"], "infeasible")
        for name, function in solvers.SOLVERS.items():
            with self.subTest(name):
                self.assertIsNone(function(problem, seed=1)["assignment"])

    def test_a_solver_verdict_is_never_trusted(self):
        problem = P.AssignmentProblem(items=("a",), engines=("x", "y"), cost={("a", "x"): 1.0})
        result = solvers._result("rogue", "classical-heuristic", problem, [{"a": "y"}], 0, {})
        self.assertEqual((result["status"], result["assignment"]), ("no-feasible-sample", None))


class QaoaTests(unittest.TestCase):
    def test_the_state_is_normalised_and_starts_uniform(self):
        problem = P.random_problem(1, items=3, engines=2)
        form = Formulation(problem)
        n = form.qubo.n
        energies = [form.qubo.energy([(k >> q) & 1 for q in range(n)]) for k in range(1 << n)]
        sim = qaoa._Simulator(energies, form.qubo.scale())
        self.assertTrue(all(abs(p - 1 / (1 << n)) < 1e-12 for p in sim.state([0.0], [0.0])))
        self.assertAlmostEqual(sum(sim.state([0.7, 0.2], [0.3, 0.9])), 1.0, places=12)
        cvar = sim.expectation(sim.state([0.7], [0.3]), 0.25)
        self.assertLessEqual(cvar, sim.expectation(sim.state([0.7], [0.3]), None) + 1e-12)

    def test_qaoa_answers_are_judged_and_reported(self):
        problem = P.random_problem(7, items=3, engines=2, separations=1)
        _, optimum, _ = P.exhaustive(problem)
        result = qaoa.solve_qaoa(problem, seed=2, depth=1, shots=512, restarts=1, max_evals=60)
        self.assertEqual(result["family"], "quantum-simulation")
        self.assertGreaterEqual(result["objective"], optimum - 1e-9)
        details = result["details"]
        self.assertTrue(0 <= details["groundStateProbability"] <= 1)
        self.assertEqual(result["samples"], 512)
        self.assertIn("no speedup", details["note"])
        circuit = details["circuit"]
        self.assertEqual(circuit["cx"], 2 * circuit["zzTerms"])
        self.assertEqual(result, qaoa.solve_qaoa(problem, seed=2, depth=1, shots=512, restarts=1, max_evals=60))

    def test_too_many_qubits_are_refused_not_attempted(self):
        problem = P.random_problem(1, items=9, engines=3)
        result = qaoa.solve_qaoa(problem, seed=1)
        self.assertEqual((result["status"], result["assignment"]), ("refused", None))
        with self.assertRaises(ValueError):
            qaoa.solve_qaoa(P.random_problem(1, items=2, engines=2), cvar=1.5)

    def test_nelder_mead_finds_a_quadratic_minimum(self):
        point, value, _ = qaoa.nelder_mead(lambda p: (p[0] - 1) ** 2 + (p[1] + 2) ** 2, [0.0, 0.0], max_evals=400)
        self.assertLess(value, 1e-6)
        self.assertAlmostEqual(point[0], 1, places=2)

    @unittest.skipUnless(importlib.util.find_spec("qiskit"), "Qiskit is optional")
    def test_the_simulator_agrees_with_qiskit(self):
        from engineering_os.fiqr import bench
        self.assertTrue(bench.qiskit_cross_check()["agrees"])


class ScheduleTests(unittest.TestCase):
    def jobs(self):
        return [schedule.Job("a", 3, (("x", 1.0), ("y", 2.0)), paths=("src/a",)),
                schedule.Job("b", 2, (("x", 1.0),), deps=("a",), paths=("src/b",)),
                schedule.Job("c", 4, (("y", 1.0),), paths=("src/a/deep.py",), deadline=3)]

    def test_the_validator_names_every_violation(self):
        problem = schedule.ScheduleProblem(self.jobs(), {"x": 1, "y": 1}, budget=10.0)
        good = {"a": {"engine": "x", "start": 0}, "b": {"engine": "x", "start": 3}, "c": {"engine": "y", "start": 3}}
        verdict = schedule.check(problem, good)
        self.assertTrue(verdict["feasible"], verdict)
        self.assertEqual((verdict["makespan"], verdict["tardiness"]), (7, 4))
        cases = {
            "precedence": ({**good, "b": {"engine": "x", "start": 2}}, "before"),
            "path overlap": ({**good, "c": {"engine": "y", "start": 2}}, "share files"),
            "unauthorised": ({**good, "c": {"engine": "x", "start": 7}}, "not authorised"),
            "negative": ({**good, "a": {"engine": "x", "start": -1}}, "non-negative"),
            "missing": ({"a": good["a"], "b": good["b"]}, "unscheduled"),
        }
        for name, (plan, word) in cases.items():
            with self.subTest(name):
                verdict = schedule.check(problem, plan)
                self.assertFalse(verdict["feasible"])
                self.assertTrue(any(word in v for v in verdict["violations"]), verdict["violations"])
        crowded = schedule.ScheduleProblem([schedule.Job("p", 2, (("x", 0.0),)), schedule.Job("q", 2, (("x", 0.0),))], {"x": 1})
        self.assertIn("at once", " ".join(schedule.check(crowded, {"p": {"engine": "x", "start": 0},
                                                                    "q": {"engine": "x", "start": 1}})["violations"]))
        poor = schedule.ScheduleProblem(self.jobs(), {"x": 1, "y": 1}, budget=2.5)
        self.assertIn("budget", " ".join(schedule.check(poor, good)["violations"]))

    def test_definitions_are_checked(self):
        with self.assertRaises(schedule.ScheduleError):
            schedule.ScheduleProblem([schedule.Job("a", 1, (("x", 1.0),), deps=("b",)),
                                      schedule.Job("b", 1, (("x", 1.0),), deps=("a",))], {"x": 1})
        for job in (schedule.Job("a", 0, (("x", 1.0),)), schedule.Job("a", 1, ()),
                    schedule.Job("a", 1, (("z", 1.0),)), schedule.Job("a", 1, (("x", math.nan),))):
            with self.subTest(job=job), self.assertRaises(schedule.ScheduleError):
                schedule.ScheduleProblem([job], {"x": 1})

    def test_heuristic_plans_are_valid_and_never_beat_the_lower_bound(self):
        for seed in range(5):
            problem = schedule.random_schedule(seed, jobs=14, budget_ratio=1.5 if seed % 2 else None)
            for name in ("critical-path-sgs", "sgs-annealing"):
                with self.subTest(seed=seed, solver=name):
                    result = schedule.SOLVERS[name](problem, seed=seed)
                    if result["plan"] is None:
                        continue
                    self.assertTrue(schedule.check(problem, result["plan"])["feasible"])
                    self.assertGreaterEqual(result["makespan"], problem.lower_bound())

    def test_without_ortools_cp_sat_is_unavailable_not_skipped(self):
        problem = schedule.random_schedule(1, jobs=4)
        with mock.patch.dict("sys.modules", {"ortools": None, "ortools.sat": None, "ortools.sat.python": None}):
            result = schedule.solve_cpsat(problem)
        self.assertEqual((result["status"], result["plan"]), ("unavailable", None))

    @unittest.skipUnless(HAS_ORTOOLS, "OR-Tools is optional")
    def test_cp_sat_optimum_is_never_beaten_by_a_heuristic(self):
        for seed in range(4):
            problem = schedule.random_schedule(seed, jobs=10, budget_ratio=1.4)
            exact = schedule.solve_cpsat(problem, seed=1)
            if exact["status"] != "optimal":
                continue
            self.assertTrue(schedule.check(problem, exact["plan"])["feasible"])
            for name in ("critical-path-sgs", "sgs-annealing"):
                heuristic = schedule.SOLVERS[name](problem, seed=1)
                if heuristic["objective"] is not None:
                    self.assertGreaterEqual(heuristic["objective"], exact["objective"] - 1e-9)


class PortfolioTests(unittest.TestCase):
    def candidate(self, **changes):
        values = dict(name="greedy", family="classical-heuristic", available=True, trials=20, feasible=20,
                      mean_gap=0.05, p95_ms=1.0, cost_usd=0.0, evidence="c" * 64)
        values.update(changes)
        return portfolio.SolverCandidate(**values)

    def test_wilson_bounds(self):
        self.assertAlmostEqual(portfolio.wilson_lower(9, 10), 0.5958, places=3)
        self.assertEqual(portfolio.wilson_lower(0, 0), 0.0)
        self.assertGreater(portfolio.wilson_lower(100, 100), 0.96)

    def test_records_are_checked(self):
        for change in ({"p95_ms": math.nan}, {"feasible": 21}, {"evidence": "abc"}, {"available": 1},
                       {"family": "quantum-magic"}, {"mean_gap": -0.1}, {"name": "Bad Name"}, {"trials": 2.0}):
            with self.subTest(change), self.assertRaises(portfolio.PortfolioError):
                self.candidate(**change)

    def test_selection_order_and_every_rejection(self):
        candidates = [
            self.candidate(name="exact", family="classical-exact", mean_gap=0.0, p95_ms=50.0),
            self.candidate(name="fast", mean_gap=0.0, p95_ms=2.0),
            self.candidate(name="unknown-gap", mean_gap=None, p95_ms=0.1),
            self.candidate(name="hardware", family="quantum-hardware", mean_gap=0.0),
            self.candidate(name="few", trials=3, feasible=3),
            self.candidate(name="flaky", feasible=14),
            self.candidate(name="slow", p95_ms=500.0),
            self.candidate(name="paid", cost_usd=1.0),
            self.candidate(name="absent", available=False),
        ]
        # 20 of 20 feasible has a Wilson lower bound near 0.84, so the default 0.9 admits nobody.
        self.assertIsNone(portfolio.select_solver(candidates, max_ms=100.0)["selected"])
        result = portfolio.select_solver(candidates, max_ms=100.0, min_feasibility=0.8)
        self.assertEqual(result["selected"], "fast")
        self.assertEqual([row["name"] for row in result["ranking"]], ["fast", "exact", "unknown-gap"])
        self.assertEqual(set(result["rejected"]), {"hardware", "few", "flaky", "slow", "paid", "absent"})
        self.assertEqual(result["policy"], portfolio.POLICY)
        allowed = portfolio.select_solver(candidates, max_ms=100.0, min_feasibility=0.8, allow_hardware=True)
        self.assertEqual([row["name"] for row in allowed["ranking"]], ["hardware", "fast", "exact", "unknown-gap"])  # 1 ms beats 2 ms at equal gap
        self.assertIsNone(portfolio.select_solver([], max_ms=1.0)["selected"])
        with self.assertRaises(portfolio.PortfolioError):
            portfolio.select_solver([self.candidate(), self.candidate()], max_ms=1.0)
        with self.assertRaises(portfolio.PortfolioError):
            portfolio.select_solver(candidates, max_ms=math.inf)


if __name__ == "__main__":
    unittest.main()
