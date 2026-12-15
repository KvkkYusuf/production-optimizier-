---
trigger: model_decision
description: Performance, scalability, database efficiency, background jobs, and frontend responsiveness requirements.
---
# Performance Rules
- Establish baseline measurements before optimizing. Avoid speculative caching and premature microservices.
- Never run OR-Tools solving inside an HTTP request. Submit a job; return run ID; expose status/result endpoints.
- Bound solver wall time, memory, worker concurrency, queue depth, and input horizon. Support cancellation and idempotent retries.
- Prevent N+1 queries; paginate list endpoints; select only needed columns; add indexes from measured query plans and access patterns.
- Use transactions for related writes; keep transactions short. Do not hold DB transactions open while solver runs or external services are called.
- Use connection pooling and explicit timeouts for DB, Redis, and external integrations.
- For large imports, stream/chunk and validate before commit; do not load unbounded files into memory.
- Frontend: route-level code splitting, server pagination, debounced search, bounded tables, virtualize large grids, avoid unnecessary rerenders, and show loading/error/empty states.
- Add indexes for tenant/site filters, foreign keys, status/date filters, and common scheduling lookups only after confirming query patterns.
- Instrument API latency, DB query duration, queue wait, solver runtime, memory, error rate, and frontend Web Vitals.
- Treat performance thresholds in `docs/04_PERFORMANCE_SLOS.md` as initial targets; record test environment and revise only with measured evidence.
