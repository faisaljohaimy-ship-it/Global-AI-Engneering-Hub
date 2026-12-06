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
     - a normalised absolute worktree, optionally inside allowed roots, with no backslash: Git treats one as a folder separator where it protects NTFS, so `.git\x` names a `.git` folder;
     - refusal of a `.git` folder in the spellings Git itself refuses, in the worktree and in the file scope: a case-insensitive system's `.GIT`, Windows' `.git.`, `.git::$DATA` and short name `GIT~1`, and HFS+'s `.git` with code points it ignores (such as U+200C). Like Git, it does not refuse `GIT~2`, the short name Windows gives `.git` when `GIT~1` is taken;
     - finite cost and runtime limits, with `maxCostUsd` at most six decimals, the precision a plan counts money in;
     - the rule that a task's branch prefix matches its engine.
   - States: `queued`, `claimed`, `running`, `verifying`, `retry_wait`, `blocked`, `completed`, `failed`, `cancelled`.
   - Every transition needs the current fencing token. A claim, and the expiry of a stale lease, issue a new token, so a holder that lost its lease is fenced out. A renewal never shortens a lease. Attempts count from 0, so a record whose attempt has reached `maxAttempts` is refused.
   - Evidence belongs to one attempt. A queued task carries none, a claim starts with none, a retry clears it, and completion needs receipts recorded during the attempt that completes.
   - The clock is the caller's. These functions cannot tell a wrong clock from a right one, so whatever persists the records must pass one trusted, monotonic clock.
   - `validate_graph` refuses cycles, unknown dependencies, duplicate ids and plans of more than 1024 tasks (terminal ones included; the scheduler takes at most 256 live tasks). It returns a deterministic topological order and the pairs that must never run at the same time:
     - tasks in one repository whose file scopes overlap (a path equal to, or inside, a path of the other), compared without case or Unicode-form differences. The overlaps are found in one pass over all paths, sorted so each path comes just before the paths inside it; memory is one key per path. Here, 1024 tasks of 200 paths of 255 ASCII characters took 13 to 17 s, most of it the coordination store's own path checks, and about 120 MB beyond the records themselves (a process peak near 210 MB). Paths under a folder such as `.github`, whose folded form holds `.git`, took 22 to 25 s, since each part is then checked, and paths of characters that fold to three (U+FB03 to "ffi") together with one outside the BMP took 600 to 650 MB beyond the records;
     - tasks in one repository on the same branch (the coordination store lets one active task own a branch);
     - tasks that share a worktree (one worktree holds one checkout).
2. **Engine assignment (`problem.py`, `qubo.py`).**
   - Hard constraints: eligibility (authorisation), engine quotas, separated pairs (work and its review never on one engine) and the budget.
   - Authorisation is structural: an unauthorised pair has no variable in any formulation, so no solver can pick it. It is never a penalty.
   - The QUBO encodes one-hot, separation and quotas (with exact binary slack) using a penalty weight larger than the objective's whole range, so its minimum is the constrained optimum. The tests check this by brute force.
   - The budget is not encoded. Every decoded sample is judged by `problem.evaluate`, the one validator, and a sample that breaks any rule counts as infeasible. Nothing is repaired silently. The validator returns the kinds of rule a sample broke as data, not only as text, and the record counts, for each method, which rules its failed runs broke. With a budget, every eligible pair needs its spend, and an explicit 0 is one: a pair left out is refused, not read as free.
   - Arithmetic is exact. Costs, spends, the budget and the load weight are finite numbers of magnitude at most 10^15, each read as the decimal it prints as (the rule schedules use for money), so 0.1 + 0.2 is exactly 0.3. The validator scales them to one common denominator and compares integers: the budget test and the comparison of two objectives have no tolerance. Exhaustive search keeps the first of equal optima.
3. **Solvers (`solvers.py`, `qaoa.py`).** Families:
   - `classical-exact`: exhaustive search, a proof of optimality.
   - `classical-heuristic`: max-regret greedy, then local search.
   - `quantum-inspired`: SA, parallel tempering, SQA. SQA is path-integral Monte Carlo of a transverse-field Ising model: P ≥ 2 Trotter slices each carry H/P at temperature T, coupled by J = −(T/2) ln tanh(Γ/(P T)). A test checks that for one free spin the chain gives 2 cosh(Γ/T) exactly.
   - `quantum-simulation`: QAOA at depth p, with Nelder–Mead, seeded restarts, a linear-ramp start, shot sampling, optional CVaR, gate counts, a logical-depth estimate and the ground-state probability. Feasible and rejected samples are counted in shots, not in distinct bit strings.
4. **Scheduling, Q1 (`schedule.py`).** Hard constraints:
   - eligibility;
   - precedence;
   - per-engine concurrent capacity (cumulative);
   - no time overlap for jobs whose file scopes overlap;
   - the budget.

   The objective is makespan + tardiness weight × total tardiness + cost weight × cost.

   Money and the two weights are counted in whole micro-units (millionths, at most 10^9). A value with more than six decimals is refused, not rounded. The budget test is then exact integer arithmetic, the same in `check` and in every solver. A duration is an integer from 1 to 2^62 − 1; `check` reports a start outside 0 to 256 times that bound, or an engine that is not one of the job's eligible names, as a violation.

   Solvers: critical-path serial schedule generation, simulated annealing over priority and engine choice, and CP-SAT. CP-SAT uses optional intervals per engine, `add_cumulative`, `add_no_overlap` and the integer budget. Its objective is an exact integer multiple of the true objective, so OPTIMAL is a proof for the true objective; a problem is refused when a sum CP-SAT checks could pass its limit of 2^62 − 1: the objective (reduced by its coefficients' common factor and counting every engine a job may use), the cost sum when there is a budget, or twice the horizon. It is also refused when the model's variable domains, summed, could pass 2^63 − 1 (a start and an end per job, the makespan and a lateness per deadline, each up to the horizon, and a flag per eligible engine), and when CP-SAT's own validator rejects the model; the validator decides the exact edge. CP-SAT checks each side of a sum, and an interval's start plus size, at most twice the horizon, is the largest side; with OR-Tools 9.15.6755 a horizon of (2^62 − 1) // 2 solved and one more was MODEL_INVALID. A deadline at or past the horizon never binds, so the model uses the horizon in its place, and a capacity past an engine's number of jobs never binds, so the model uses that number. CP-SAT's seed is a 32-bit integer, so the model uses the given seed modulo 2^31. `from_tasks` turns validated tasks into a schedule and keeps apart every pair `validate_graph` reports.
5. **Portfolio (`portfolio.py`).** Policy `fiqr.portfolio/1.1.0` ranks solvers only from a benchmark record named by its SHA-256.
   - A solver is admitted when it ran on every instance of the suite (none refused), has enough trials, the Wilson lower bound of its feasible rate meets the threshold, and its time and cost fit the limits. The cost is read from the record: here every method runs on the local CPU, so it is 0.
   - At z = 1.96, ten straight successes give a Wilson lower bound of 0.722, and clearing the default 0.9 takes 35. With this record's ten trials per suite, the default policy admits nothing; `select` then prints the reasons and exits 1. The example below states a lower threshold explicitly.
   - Quantum hardware is never admitted without the owner's authorisation.
   - Ranking is by mean gap, then p95 time, then cost, then name.
   - It is deterministic. Bandit or Bayesian adaptation (§06) is not implemented.
   - It admits only methods this checkout configures (the benchmark's configuration tables) and this host can run. A library caller's `available` set can narrow that, not widen it.
6. **Benchmark lab (`bench.py`).** Every solver gets the same seeded instances and fixed parameters, which the record holds per solver (values a method derives from each instance, such as annealing temperatures, are listed per instance).
   - The methods and their parameters come from one table of named configurations. `solve`, `plan` and `select` use the same table, so a name in a record this checkout made, such as `qaoa-simulated-p1`, runs with the parameters recorded for it. `select` prints those parameters for each ranked name, and `sourcesMatch`: whether the source digests the record states are this checkout's. Only then do the parameters describe what `solve` and `plan` run here. A record is named by its SHA-256 and is not otherwise authenticated: an edited record can state any digests and parameters, so re-record to measure this checkout. The names are the table's: the former `solve --solver qaoa-simulated` is now `qaoa-simulated-p1`, `qaoa-simulated-p2` or `qaoa-simulated-p1-cvar`, and a result names the algorithm in `solver` and the configuration in `configuration`.
   - Gaps are measured only against a proven optimum.
   - It records p50/p95 wall time, mean CPU time, the tracemalloc peak of one extra run on the first instance, and bootstrap 95% intervals. The peak counts Python allocations only: memory OR-Tools allocates in C++ is not in it, so CP-SAT's figure understates its use.
   - A run on an instance proven infeasible is counted apart, not as a failure.
   - A run a solver refuses for the instance's size is counted in `refusedRuns`. Times, gaps and trials come only from the runs it measured. A solver refused on every instance is recorded as `refused`, with the sizes it was refused for (such as the QUBO size); one that is also not installed is recorded as `unavailable`.
   - Numbers a method reports per instance are kept as means and as ranges. For QAOA these include the qubit count and the distinct bit strings its shots sampled, with their share of all 2^n.
   - It cross-checks the QAOA simulator against Qiskit's `Statevector` when Qiskit is installed.
   - A solver that is not installed is recorded as `unavailable`, not dropped.
   - `tests/test_fiqr_bench.py` re-runs the small assignment suite from the record's seeds and parameters and requires every number except time and peak memory to match within 1e-9 relative (1e-12 absolute near zero), and requires the tables below to equal `report` output.

## Commands

```bash
python3 -m engineering_os.fiqr validate-task tasks.json --allowed-root /srv/work
python3 -m engineering_os.fiqr plan tasks.json --capacity claude-code=2 --capacity codex=2   # a proposal; runs nothing
python3 -m engineering_os.fiqr solve problem.json --solver exhaustive   # --help lists the configured names
python3 -m engineering_os.fiqr bench --out docs/evidence/fiqr-benchmarks.json
python3 -m engineering_os.fiqr report --evidence docs/evidence/fiqr-benchmarks.json   # the tables below
python3 -m engineering_os.fiqr select --evidence docs/evidence/fiqr-benchmarks.json --suite schedule-30 \
    --max-ms 10000 --min-feasibility 0.7   # ten trials cannot clear the default 0.9
```

Exit codes:

- 0: done.
- 1: the solver ran and found no feasible plan or answer, or `select` admitted no solver.
- 2: the input was refused, including a problem a solver declines for its size (QAOA above 12 qubits, an objective CP-SAT cannot hold exactly) and a malformed record, which is reported without a traceback. `report` and `select` apply one check (`bench.check_record`): a record passes only if `report` can print it and `select` can read every one of its suites. Among others, it refuses a missing field that `report` or `select` needs (they read these only when present: the source digests, a solver's parameters and memory, the means and ranges of a solver's per-instance figures except QAOA's, which `report` prints, and the Qiskit cross-check; and a solver's gap and times only when they are not null), suites that are not a non-empty list of objects, whose names are not short lowercase identifiers (1 to 64 characters of a-z, 0-9, `+`, `.`, `_` and `-`, the first a letter or digit, as a solver's name is) or that share a name, a number that is not finite or an integer past the float range anywhere in the record, a string that is not text (a lone surrogate) or that holds a control or Unicode format character or a line or paragraph separator, and, against the types and ranges `bench` writes, each solver's status, counts, times, memory, cost and gap, and the means and ranges of its per-instance figures (QAOA's shares, gate counts and depth, the QUBO size, CP-SAT's ratio to its lower bound): counts, and the ranges of per-instance counts, are integers from 0 to `10**12`, feasible and optimal runs at most the runs, each count of failed runs breaking a rule at most the failed runs, the gap's count from the optimal runs (and at least 1) to the feasible runs, times, memory, costs and per-instance figures at least 0, shares from 0 to 1, means and ranges of the same figures, each range from low to high with its mean within it, QAOA's figures all present or all absent, and present exactly for a measured quantum-simulation (QAOA) solver, a p50 time at most the p95, the mean gap and the gap interval from 0 to the largest gap, the interval from low to high, proven-optimal and proven-infeasible instances at most the instances, and, against the suite, a solver's runs, proven-infeasible runs and refusals at most its instances, proven-infeasible runs at most its infeasible instances and a gap count at most its proven optima; a measured solver has a run or a proven-infeasible run, a refused solver was refused on every instance and an unavailable one was not, each count of failed runs breaking a rule is at least 1 and together they reach the failed runs, and a solver that was refused or unavailable has no runs, proven-infeasible runs, times or gap. It also refuses an optional package's version that is not a non-empty string or null, and a Qiskit cross-check that is not null or an object holding Qiskit's version as a non-empty string, its qubits and depth as integers from 1 to `10**12`, a largest probability difference of at least 0, and an agreement that is true exactly when that difference is below 1e-9. `bench` takes a seed from `-2**63` to `2**63 - 1`, a signed 64-bit integer. The bound is a choice: this check refuses a record's seed only past the float range, about `2**1024`, and the instance seeds, which count up from the seed, can pass `2**63 - 1`. It reads each suite once, so its time grows linearly with the record. `report` escapes each ASCII punctuation character but `-` of a string it prints with a backslash (a `-` starts markup only at the start of a line, where `report` prints no string), so in CommonMark, and in pandoc's reading of GitHub Markdown, no string adds a table cell or row, raw HTML, an entity, a link, emphasis or a code span. A site that links names or numbers in rendered text, as GitHub links an @mention, an issue number or an emoji code, can still do so. The command is printed as a code span whose fence is longer than any run of backticks in it, with a space at each end where CommonMark would otherwise change its text. Names are ASCII identifiers, but other strings, such as a rule kind or a parameter, may hold any printable character, so two of them can look alike: a Cyrillic letter for a Latin one, or a blank such as U+3164, which is a letter and not a format character. Only control and format characters and separators are refused.
- 3: the chosen solver is not installed on this host (CP-SAT without OR-Tools).

Anything that is not a regular file (a device, a named pipe or a folder) is refused unread. A file larger than 4 MiB is refused after exactly 4 MiB and one byte are read: the file is read with `os.read` on its descriptor, so no buffer reads further. Files are opened without blocking, so a pipe with no writer is refused at once.

## Measured results

The results are recorded in `docs/evidence/fiqr-benchmarks.json` (schema `fiqr.bench/1.2.0`). `tests/test_fiqr_bench.py` binds the record to the source digests, re-runs the small assignment suite to check every number except time and peak memory (within 1e-9 relative, 1e-12 absolute near zero), and checks that the tables below equal `python3 -m engineering_os.fiqr report` output. Each method's fixed parameters are in the record. OR-Tools and Qiskit came from a scratch virtual environment; the hub does not install them.

How to read the tables:

- Feasible counts runs whose answer passed `problem.evaluate` or `ScheduleProblem.check`. Optimal counts runs that matched a proven optimum. A solver refused on some instances shows how many, as in `3/3 (7 refused)`.
- Gaps are computed only on instances with a proven optimum, over the runs that were feasible there.
- "Failed runs broke" counts, for each rule, the failed runs in which at least one judged sample broke it. One failed run can count under several rules. "no assignment" means the method returned none; "not one-hot" means a QUBO sample did not decode to one engine per item. A failed scheduling run is listed under its solver status instead, such as `no-plan`, `unknown` or `model_invalid`.
- Times are this host's and do not transfer to other hosts. Every method ran on the local CPU, so the recorded cost is 0.

<!-- fiqr-report:start -->
Recorded with `python3 -m engineering_os.fiqr bench` (seed 20261205) on CPython 3\.13\.18, Linux x86\_64, 4 CPUs; OR-Tools 9\.15\.6755, Qiskit 2\.6\.3. Times are this host's milliseconds. Gap is (objective − proven optimum) / optimum, with a bootstrap 95% interval.

QAOA simulator against Qiskit 2\.6\.3 `Statevector` (6 qubits, p=2): largest probability difference 4.5e-17, agrees: yes.

**assignment-small** (engines 2, items 3, quota\_slack 1, separations 1): 10 instances, optimum proven for 10, proven infeasible 0.

| Solver | Family | Feasible | Optimal | Mean gap (95% CI) | p50 ms | p95 ms | Failed runs broke |
|---|---|---|---|---|---|---|---|
| exhaustive | classical-exact | 10/10 | 10 | 0.000 (0.000 to 0.000) | 0.04 | 0.06 | – |
| greedy | classical-heuristic | 10/10 | 10 | 0.000 (0.000 to 0.000) | 0.02 | 0.03 | – |
| greedy\+local-search | classical-heuristic | 10/10 | 10 | 0.000 (0.000 to 0.000) | 0.06 | 0.07 | – |
| parallel-tempering | quantum-inspired | 10/10 | 10 | 0.000 (0.000 to 0.000) | 3.41 | 4.52 | – |
| qaoa-simulated-p1 | quantum-simulation | 10/10 | 10 | 0.000 (0.000 to 0.000) | 7.85 | 11.26 | – |
| qaoa-simulated-p1-cvar | quantum-simulation | 10/10 | 10 | 0.000 (0.000 to 0.000) | 6.70 | 7.26 | – |
| qaoa-simulated-p2 | quantum-simulation | 10/10 | 10 | 0.000 (0.000 to 0.000) | 27.66 | 32.03 | – |
| simulated-annealing | quantum-inspired | 10/10 | 10 | 0.000 (0.000 to 0.000) | 2.89 | 3.20 | – |
| simulated-quantum-annealing | quantum-inspired | 10/10 | 9 | 0.014 (0.000 to 0.042) | 11.18 | 13.29 | – |

| Simulated QAOA | Ground-state probability | Ground state feasible | Feasible shots | Qubits | Bit strings sampled (share of all) | CX gates | Logical depth (estimate) |
|---|---|---|---|---|---|---|---|
| qaoa-simulated-p1 | 0.100 | 100% | 0.301 | 5–6 | 24–51 (75%–81%) | 16.2 | 16.0 |
| qaoa-simulated-p1-cvar | 0.089 | 100% | 0.290 | 5–6 | 24–54 (73%–97%) | 16.2 | 16.0 |
| qaoa-simulated-p2 | 0.151 | 100% | 0.471 | 5–6 | 20–47 (44%–78%) | 32.4 | 30.0 |

**assignment-medium** (budget\_ratio 1\.4, engines 3, items 9, quota\_slack 0, separations 2): 10 instances, optimum proven for 10, proven infeasible 0.

| Solver | Family | Feasible | Optimal | Mean gap (95% CI) | p50 ms | p95 ms | Failed runs broke |
|---|---|---|---|---|---|---|---|
| exhaustive | classical-exact | 10/10 | 10 | 0.000 (0.000 to 0.000) | 34.37 | 61.96 | – |
| greedy | classical-heuristic | 1/10 | 0 | 0.084 (0.084 to 0.084) | 0.07 | 0.09 | no assignment 9 |
| greedy\+local-search | classical-heuristic | 1/10 | 1 | 0.000 (0.000 to 0.000) | 0.05 | 0.46 | no assignment 9 |
| parallel-tempering | quantum-inspired | 2/10 | 0 | 0.191 (0.070 to 0.312) | 19.06 | 22.34 | budget 8, not one-hot 8 |
| qaoa-simulated-p1 | quantum-simulation | refused | | | | | |
| simulated-annealing | quantum-inspired | 6/10 | 1 | 0.085 (0.032 to 0.155) | 18.13 | 18.87 | budget 4 |
| simulated-quantum-annealing | quantum-inspired | 3/10 | 0 | 0.191 (0.105 to 0.286) | 73.81 | 98.89 | budget 6, not one-hot 1 |

**schedule-12** (engines 2, jobs 12, slots 2): 10 instances, optimum proven for 10, proven infeasible 0.

| Solver | Family | Feasible | Optimal | Mean gap (95% CI) | p50 ms | p95 ms | Failed runs broke |
|---|---|---|---|---|---|---|---|
| cp-sat | classical-exact | 10/10 | 10 | 0.000 (0.000 to 0.000) | 4.74 | 147.18 | – |
| critical-path-sgs | classical-heuristic | 10/10 | 2 | 0.151 (0.069 to 0.235) | 0.19 | 0.24 | – |
| sgs-annealing | quantum-inspired | 10/10 | 8 | 0.017 (0.000 to 0.041) | 193.00 | 246.95 | – |

**schedule-30** (budget\_ratio 1\.3, engines 3, jobs 30, slots 2): 10 instances, optimum proven for 9, proven infeasible 0.

| Solver | Family | Feasible | Optimal | Mean gap (95% CI) | p50 ms | p95 ms | Failed runs broke |
|---|---|---|---|---|---|---|---|
| cp-sat | classical-exact | 10/10 | 9 | 0.000 (0.000 to 0.000) | 20.23 | 7699.77 | – |
| critical-path-sgs | classical-heuristic | 10/10 | 1 | 0.468 (0.259 to 0.689) | 0.78 | 0.96 | – |
| sgs-annealing | quantum-inspired | 10/10 | 3 | 0.072 (0.026 to 0.121) | 742.48 | 891.55 | – |
<!-- fiqr-report:end -->

**What the numbers support.**

- At these sizes the exact methods, exhaustive search and CP-SAT, are the right default. They reached the proven optimum on every instance that has one. On the 30-job suite, CP-SAT hit its 10 s limit on one instance without a proof. With ten runs the p95 time is interpolated between the two slowest runs, so it reflects that run and the slowest proven one, not a typical run: it is more than two hundred times the median.
- On the small assignment, every method reached the optimum on every instance except simulated quantum annealing, which missed it once. For QAOA this shows little: its 1024 shots, over 32 or 64 bit strings (5 or 6 qubits), drew 24 to 51 distinct strings per instance with `qaoa-simulated-p1` (75% to 81% of all) and 20 to 47 with `qaoa-simulated-p2` (44% to 78%), and with a mean ground-state probability of 0.100 and 0.151, an expected 103 and 155 shots landed on the ground state. The CVaR variant, `qaoa-simulated-p1-cvar`, is in the table above. Exhaustive search, on the same instances, had a p95 time below the median time of every QAOA configuration.
- On the medium assignment the budget binds, and the QUBO methods do not see it. Simulated annealing was feasible on 6 of 10 instances, simulated quantum annealing on 3 and parallel tempering on 2. Most of their failed runs broke the budget; some also returned samples that were not one-hot. Greedy found no assignment on 9 of 10.
- For scheduling, SGS annealing beat the critical-path rule (mean gap 0.017 against 0.151 at 12 jobs, 0.072 against 0.468 at 30) and ran more than a hundred times longer. Neither matched CP-SAT.
- QAOA simulation is a correct research instrument, cross-checked against Qiskit, and no more. None of this shows any advantage for quantum or quantum-inspired methods, and none is claimed.

`tests/test_fiqr_bench.py` checks each figure in this list against the record.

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
| L03 Adaptive Agent Orchestration | Reuses the coordination store's validators. Adds dependencies, conflict detection (overlapping paths, a shared branch or worktree) and fencing tokens to the task record. It does not replace `TaskStore`. |
| L13 Advanced Engineering Reasoning | Scheduling and assignment optimisation with proofs of optimality where exact methods finish. |
| L19 Engineering Economics | Budgets are hard constraints. Measured costs come only from records. |
| L20 Independent Engineering Assurance | One validator for every answer. The evidence is bound to source digests. |
| L01, L02, L04–L12, L14–L18 | Unchanged by this slice. |

## Not proven by this slice

- That any engine (Claude Code or Codex) is available. FIQR plans; it starts nothing.
- Any quantum hardware behaviour, noise or speedup.
- Timing on any other host.
- Durable execution, queues, dashboards, gateways and services from the directive. None is part of this slice.
- That conflicting work is blocked at run time. The coordination store refuses a second active task on the same branch, but not two tasks on different branches whose paths overlap. FIQR's planner keeps such tasks apart in a plan; nothing yet enforces the plan.

Accepted limits:

- CI installs neither OR-Tools nor Qiskit. There, the CP-SAT model and the Qiskit cross-check are skipped tests, and CP-SAT counts as not available. They were run on this host in the scratch virtual environment, where all 200 FIQR tests passed (six are skipped without them: five need OR-Tools, including the two CP-SAT seed tests and the validator's edge, and one needs Qiskit). CI checks the bounds that refuse a problem before OR-Tools is imported, but a change to the CP-SAT model itself is caught only where OR-Tools is installed.
- Fencing tokens are integers below 2^53. A task would need about 9 × 10^15 claims or expiries to reach that, so overflow is not handled.
- The clock is the caller's (see the contract section).
