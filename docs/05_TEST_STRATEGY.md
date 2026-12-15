# Test Strategy and Quality Gates

## Test pyramid
1. Unit: domain calculations, validators, state transitions, objective components, constraint helpers.
2. Integration: API + PostgreSQL, migrations, Redis queue/worker, import pipeline, authorization.
3. End-to-end: login, role permissions, order entry/import, planning run, Gantt review, approval, actual production entry, KPI.
4. Non-functional: security, load, resilience, backup/restore, accessibility.

## Required test suites
- Tenant/site isolation matrix for all roles and all data access patterns.
- Inventory arithmetic and unit consistency; decimal precision and stock reservation concurrency.
- Calendar edge cases: overnight shifts, daylight-saving transitions, holidays, maintenance overlaps.
- Scheduling constraints: compatibility, capacity, machine no-overlap, precedence, frozen operations, setup, split lots, unavailable windows.
- Solver outcomes: OPTIMAL, FEASIBLE, INFEASIBLE, UNKNOWN/TIME_LIMIT, MODEL_INVALID, CANCELLED.
- Import: malformed file, oversized file, duplicate rows, invalid units, formula payload, partial row errors, retry/idempotency.
- Failure injection: DB unavailable, Redis unavailable, worker crash, duplicate job, external integration timeout, stale plan version.

## CI gates
- Format + lint + type check.
- Unit and integration tests.
- Migration check on clean DB and representative prior schema.
- Dependency and secret scanning.
- Build frontend/backend containers.
- E2E smoke for critical workflows.

## Test data
Use generated synthetic data with documented distributions. No customer or factory production data in CI. Keep a small deterministic solver fixture for regression tests.

## Completion evidence
Each phase report must list acceptance criteria, commands run, pass/fail counts, known limitations, security review, performance measurements, and unresolved risks.
