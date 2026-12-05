# F1 Infinity Quantum Runtime (FIQR): vertical slice

FIQR is the product name of a planning and optimisation layer for F1. In this slice
every line runs as classical code on a CPU:

- no quantum hardware;
- no quantum cloud service or other paid service;
- no network call, no model call, no agent start.

"Quantum" covers three separate things, and this document never mixes them:

| Term | Meaning here | In this slice |
|---|---|---|
| Quantum execution | A circuit or anneal on a real quantum device | Not used. Q4 (D-Wave) and any hardware run is **BLOCKED** until the owner authorises a provider. |
| Quantum simulation | A noiseless state-vector simulation on this CPU | QAOA (`qaoa.py`). To build the cost operator it enumerates all 2^n bit strings, so it cannot be faster than exhaustive search. |
| Quantum-inspired | Classical algorithms that borrow ideas from physics | Simulated annealing, parallel tempering and simulated quantum annealing (path-integral Monte Carlo). |

No speedup or quantum advantage is claimed or implied.

## What the slice does

1. **Task contract (`contract.py`).** `F1QuantumTask`, schema `fiqr.task/1.0.0`, is checked field by field.
   - It reuses the coordination store's rules (`engineering_os.orchestration`): engines, `claude/` or `codex/` branches, relative file scope with no `..`, `.git` or globs, digest-only receipts, and refusal of credential-shaped text.
   - It adds:
     - a full commit id;
     - a normalised absolute worktree, optionally inside allowed roots;
     - finite cost and runtime limits;
     - the rule that a task's branch prefix matches its engine.
   - States: `queued`, `claimed`, `running`, `verifying`, `retry_wait`, `blocked`, `completed`, `failed`, `cancelled`.
   - Every transition needs the current fencing token. A claim, and the expiry of a stale lease, issue a new token, so a holder that lost its lease is fenced out.
   - Completion needs evidence receipts.
   - `validate_graph` refuses cycles, unknown dependencies and duplicate ids. It returns a deterministic topological order and the task pairs whose file scopes overlap.
2. **Engine assignment (`problem.py`, `qubo.py`).**
   - Hard constraints: eligibility (authorisation), engine quotas, separated pairs (work and its review never on one engine) and the budget.
   - Authorisation is structural: an unauthorised pair has no variable in any formulation, so no solver can pick it. It is never a penalty.
   - The QUBO encodes one-hot, separation and quotas (with exact binary slack) using a penalty weight larger than the objective's whole range, so its minimum is the constrained optimum. The tests check this by brute force.
   - The budget is not encoded. Every decoded sample is judged by `problem.evaluate`, the one validator, and a sample that breaks any rule counts as infeasible. Nothing is repaired silently.
3. **Solvers (`solvers.py`, `qaoa.py`).** Families:
   - `classical-exact`: exhaustive search, a proof of optimality.
   - `classical-heuristic`: max-regret greedy, then local search.
   - `quantum-inspired`: SA, parallel tempering, SQA.
   - `quantum-simulation`: QAOA at depth p, with Nelder–Mead, seeded restarts, a linear-ramp start, shot sampling, optional CVaR, gate counts, a logical-depth estimate and the ground-state probability.
4. **Scheduling, Q1 (`schedule.py`).** Hard constraints:
   - eligibility;
   - precedence;
   - per-engine concurrent capacity (cumulative);
   - no time overlap for jobs whose file scopes overlap;
   - the budget.

   The objective is makespan + tardiness weight × total tardiness + cost weight × cost.

   Solvers: critical-path serial schedule generation, simulated annealing over priority and engine choice, and CP-SAT. CP-SAT uses optional intervals per engine, `add_cumulative`, `add_no_overlap` and an integer-scaled budget. `from_tasks` turns validated tasks into a schedule.
5. **Portfolio (`portfolio.py`).** Policy `fiqr.portfolio/1.0.0` ranks solvers only from a benchmark record named by its SHA-256.
   - A solver is admitted when it has enough trials, the Wilson lower bound of its feasible rate meets the threshold, and its time and cost fit the limits.
   - Quantum hardware is never admitted without the owner's authorisation.
   - Ranking is by mean gap, then p95 time, then cost, then name.
   - It is deterministic. Bandit or Bayesian adaptation (§06) is not implemented.
6. **Benchmark lab (`bench.py`).** Every solver gets the same seeded instances and fixed, recorded parameters.
   - Gaps are measured only against a proven optimum.
   - It records p50/p95 wall time, mean CPU time, tracemalloc peak and bootstrap 95% intervals.
   - It cross-checks the QAOA simulator against Qiskit's `Statevector` when Qiskit is installed.
   - A solver that is not installed is recorded as `unavailable`, not dropped.

## Commands

```bash
python3 -m engineering_os.fiqr validate-task tasks.json --allowed-root /srv/work
python3 -m engineering_os.fiqr plan tasks.json --capacity claude-code=2 --capacity codex=2   # a proposal; runs nothing
python3 -m engineering_os.fiqr solve problem.json --solver exhaustive
python3 -m engineering_os.fiqr bench --out docs/evidence/fiqr-benchmarks.json
python3 -m engineering_os.fiqr select --evidence docs/evidence/fiqr-benchmarks.json --suite schedule-30 --max-ms 1000
```

Exit codes: 0 means done; 1 means no feasible plan or answer was found; 2 means the input was refused.

## Measured results

The results are recorded in `docs/evidence/fiqr-benchmarks.json`, which is bound to the source digests by `tests/test_fiqr_bench.py`.

- Host: CPython 3.13.18, Linux x86_64, 4 CPUs.
- Optional packages: OR-Tools 9.15.6755 and Qiskit 2.6.3, from a scratch virtual environment.
- 10 seeded instances per suite.

Times are this host's milliseconds and do not transfer to other hosts. Gap is (objective − proven optimum) / optimum.

**Assignment, small (3 items, 2 engines, about 6 QUBO variables)**

| Solver | Feasible | Optimal | Mean gap | p50 ms |
|---|---|---|---|---|
| exhaustive | 10/10 | 10 | 0 | 0.03 |
| greedy, greedy+local-search | 10/10 | 10 | 0 | ≤0.03 |
| simulated annealing | 10/10 | 10 | 0 | 2.27 |
| parallel tempering | 10/10 | 10 | 0 | 2.43 |
| simulated quantum annealing | 10/10 | 8 | 0.030 (95% CI 0 to 0.079) | 7.86 |
| QAOA p=1 (simulated) | 10/10 | 10 | 0 | 7.49 |
| QAOA p=1, CVaR 0.2 (simulated) | 10/10 | 10 | 0 | 11.77 |
| QAOA p=2 (simulated) | 10/10 | 10 | 0 | 28.02 |

The QAOA ground-state probability averaged 0.100 at p=1, 0.089 at p=1 with CVaR, and 0.151 at p=2. It reached the optimum because 1024 shots of a 6-qubit distribution cover nearly every bit string. Exhaustive search over the same space took 0.03 ms.

The Qiskit cross-check (6 qubits, p=2) agrees: the largest probability difference is 4.5e-17.

**Assignment, medium (9 items, 3 engines, binding budget, about 28 QUBO variables)**

| Solver | Feasible | Optimal | Mean gap (feasible runs) | p50 ms |
|---|---|---|---|---|
| exhaustive | 10/10 | 10 | 0 | 15.26 |
| greedy | 1/10 | 0 | 0.084 | 0.03 |
| greedy+local-search | 1/10 | 1 | 0 | 0.03 |
| simulated annealing | 6/10 | 1 | 0.085 | 9.01 |
| parallel tempering | 2/10 | 0 | 0.191 | 9.79 |
| simulated quantum annealing | 1/10 | 0 | 0.123 | 57.69 |
| QAOA p=1 (simulated) | refused | | | |

QAOA was refused at 28 qubits, above the 12-qubit simulator limit. The QUBO methods do not see the budget, so their failures here are mostly over-budget samples.

**Scheduling (CP-SAT, 1 worker, time limit 5 s or 10 s)**

| Suite | Solver | Optimal / proven | Mean gap | p50 ms | p95 ms |
|---|---|---|---|---|---|
| 12 jobs, 2 engines | CP-SAT | 10/10 | 0 | 4.89 | 144.63 |
| | critical-path SGS | 2/10 | 0.151 | 0.19 | 0.26 |
| | SGS annealing | 8/10 | 0.017 | 192.75 | 211.65 |
| 30 jobs, 3 engines, budget | CP-SAT | 9/10 proven | 0 | 18.66 | 7313.61 |
| | critical-path SGS | 1/9 | 0.469 | 0.80 | 0.85 |
| | SGS annealing | 3/9 | 0.072 | 697.15 | 824.68 |

In the 30-job suite, one instance reached the time limit without a proof of optimality. Gaps there are computed over the 9 proven instances.

**What the numbers support.** For these sizes, exact methods (exhaustive search, CP-SAT) are the right default. Simulated annealing is the best of the QUBO-based heuristics. QAOA simulation is a correct research instrument, cross-checked against Qiskit, and no more. None of this shows any advantage for quantum or quantum-inspired methods.

## Algorithms in the directive

| Item | Status |
|---|---|
| Q1 CP-SAT resource optimiser | Implemented. Optional: it needs OR-Tools, and returns `unavailable` without it. |
| Q2 QUBO with verification after solving | Implemented, with exact slack and a safe penalty. Every sample is validated. |
| Q3 QAOA simulation (seeds, shots, depth, gate counts, CVaR) | Implemented on the CPU state vector. Warm-starting from a classical solution is not implemented. |
| Q4 D-Wave adapter | **BLOCKED.** It needs the owner's authorisation and an account. `dimod`/`dwave-samplers` are not installed and the local SA/SQA stand in for them. |
| Q5 Quantum-inspired (SA, SQA, parallel tempering, local search) | Implemented. |
| Q6 Grover and amplitude estimation | **NOT RUN.** It is a research item and has no code. |
| Q7 Tensor networks | **NOT RUN.** It has no code. |
| §06 Adaptive routing (bandit or Bayesian) | **NOT RUN.** Only the deterministic policy exists. |

## Dependencies

The core is standard-library Python and runs on CI's Python 3.12. OR-Tools (Apache-2.0) and Qiskit (Apache-2.0) are imported lazily inside functions, only if installed.

Neither is admitted to `catalog/registry.json`, and the hub never installs them. They were installed in a scratch virtual environment outside Git only to record the evidence and the cross-check. Admitting them means following the registry's admission path:

- a pinned revision;
- license, security and commercial reviews;
- an owner decision.

## Place in the twenty layers

FIQR is not yet bound in `governance/layers.json`. Its tests are listed as `unbound` in `docs/specs/gaie-20-layers/LAYERS.md`. Source code that exists here is not called operational: no layer receipt covers FIQR.

| Layer | Relation |
|---|---|
| L03 Adaptive Agent Orchestration | Reuses the coordination store's validators. Adds dependencies, path-conflict detection and fencing tokens to the task record. It does not replace `TaskStore`. |
| L13 Advanced Engineering Reasoning | Scheduling and assignment optimisation with proofs of optimality where exact methods finish. |
| L19 Engineering Economics | Budgets are hard constraints. Measured costs come only from records. |
| L20 Independent Engineering Assurance | One validator for every answer. The evidence is bound to source digests. |
| L01, L02, L04–L12, L14–L18 | Unchanged by this slice. |

## Not proven by this slice

- That any engine (Claude Code or Codex) is available. FIQR plans; it starts nothing.
- Any quantum hardware behaviour, noise or speedup.
- Timing on any other host.
- Durable execution, queues, dashboards, gateways and services from the directive. None is part of this slice.
