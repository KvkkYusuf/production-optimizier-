# Performance and Reliability Baseline

These are initial engineering targets for MVP, not claims of measured performance. Validate using representative synthetic factory data and revise with evidence.

## 1. Initial service objectives
| Area | Initial target | Measurement |
|---|---:|---|
| Standard read API | p95 <= 500 ms | excluding network/client time, representative load |
| Standard write API | p95 <= 700 ms | excluding long-running imports/solver jobs |
| API availability in pilot | >= 99.5% monthly | health checks + error budget |
| UI route transition | p75 <= 2.5 s | production build, realistic desktop |
| Core Web Vitals | LCP <= 2.5 s, INP <= 200 ms, CLS <= 0.1 | field or lab measurement |
| Solver submission | response <= 1 s | returns run ID; never waits for solve |
| Solver execution | bounded by configured max runtime | capture runtime/status/gap; no universal promise |
| Import | bounded by file/row/time limits | report throughput and peak memory |

## 2. Load-test profiles
- Pilot profile: 10 concurrent users, 1 site, 10k orders/operations-equivalent synthetic rows.
- Growth profile: 50 concurrent users, 5 sites, 100k historical/operational rows.
- Stress profile: increase concurrency and data until latency/error/resource limits are reached; record the breaking point.
These are test scenarios, not assumed customer capacity. Adjust after discovery.

## 3. Backend and database
- Paginate list endpoints; impose maximum page size.
- Avoid N+1 queries; use explicit eager loading only where needed.
- Index tenant/site filters and measured search/order predicates; inspect EXPLAIN ANALYZE for slow queries.
- Use connection pools and bounded pool sizes; set DB statement and transaction timeouts.
- Keep transactions short; do not hold locks while solving or calling external systems.
- Use Redis only for jobs/cache where justified; PostgreSQL remains source of truth.

## 4. Optimization performance
- Solver runs in isolated worker with configurable time/memory/concurrency limits.
- Validate and normalize input before model construction; cap planning horizon, orders, operations, and candidate machines.
- Persist input snapshot and run metadata; support cancellation and bounded retries.
- Track queue wait, model-build time, solver time, objective, bound, gap, memory, and unscheduled operations.
- Return FEASIBLE when a valid incumbent exists but optimality is unproven; never mislabel it OPTIMAL.

## 5. Frontend
- Paginate/virtualize order and operation tables; virtualize Gantt rows/time windows for large schedules.
- Split routes and load heavy chart/Gantt modules on demand.
- Debounce search/filter inputs; cancel stale requests; avoid repeated full-page refreshes.
- Use optimistic UI only for reversible low-risk actions; approvals and inventory mutations require server confirmation.

## 6. Reliability and observability
- Timeouts on every network boundary; retries only for transient errors and idempotent operations.
- Circuit-break or pause failing integrations; dead-letter poison messages.
- Monitor API p50/p95/p99, error rate, DB pool saturation, slow queries, queue depth/age, worker failures, solver outcomes, memory/CPU, and integration lag.
- Alerts for backup failure, queue backlog, repeated auth failures, worker crash loops, and telemetry freshness loss.

## 7. Performance acceptance
A phase cannot pass if its representative test exceeds agreed thresholds without an approved exception. Attach test environment, dataset size, concurrency, hardware, p50/p95/p99, throughput, CPU/RAM, DB query profile, and solver metrics to the phase report.
