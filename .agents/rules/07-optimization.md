---
trigger: model_decision
description: Apply when changing production scheduling, OR-Tools models, objective functions, constraints, solver execution, or schedule explanations.
---
# Optimization Rules
- OR-Tools CP-SAT is the deterministic scheduling engine. ML may forecast inputs later; it must not silently override hard constraints.
- Separate hard constraints from soft objectives. Hard constraints include machine compatibility, no machine overlap, operation precedence, maintenance/closed windows, and frozen completed/in-progress work.
- Missing or untrusted rates/routes/setup durations must produce validation warnings or block the affected schedule; never invent defaults.
- Represent time in integer planning slots with documented granularity and timezone conversion. Use integer-scaled objective coefficients; document scaling and overflow bounds.
- Persist immutable input snapshot, model version, solver version/config, status, objective, best bound, gap, runtime, warnings, and result.
- Distinguish OPTIMAL, FEASIBLE, INFEASIBLE, UNKNOWN, MODEL_INVALID, CANCELLED, and TIME_LIMIT outcomes. Never label FEASIBLE as optimal.
- Ensure deterministic replay where possible: persist seed, time limit, solver parameters, and normalized input snapshot.
- Provide infeasibility diagnostics or actionable constraint explanations; do not hide unscheduled operations.
- Solver creates draft plans only. Approval/activation is a separate authorized workflow.
- Test constraints independently and with adversarial edge cases: zero capacity, unavailable machine, overlapping shifts, overnight shifts, setup transitions, split orders, and fixed operations.
