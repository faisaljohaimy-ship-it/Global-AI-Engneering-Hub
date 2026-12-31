"""F1 Infinity Quantum Runtime (FIQR): a vertical slice.

"Quantum" names the product. Everything here runs as classical code on a CPU:

- `contract`: the F1QuantumTask record, its fenced state machine, and plan checks.
- `problem`, `qubo`: engine assignment with hard authorisation, and its QUBO form.
- `solvers`: exhaustive, greedy and local search, simulated annealing, parallel
  tempering and simulated quantum annealing (quantum-inspired, classical).
- `qaoa`: QAOA on a noiseless statevector simulated here, a research artifact.
- `schedule`: Q1 scheduling with CP-SAT (optional OR-Tools) and heuristics.
- `portfolio`: deterministic solver selection from measured records only.
- `bench`: the benchmark lab that produces those records.

No module calls a model, a provider, a network service or quantum hardware. A
plan is a proposal: nothing here starts an agent or changes a repository.
"""

VERSION = "0.1.0"
