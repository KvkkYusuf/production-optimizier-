---
trigger: manual
description: Release-readiness checklist for security, reliability, data integrity, performance, and pilot deployment.
---
# Release Gate (manual @mention)
- [ ] No critical/high unresolved security findings.
- [ ] Tenant/site isolation tests pass for all changed endpoints and jobs.
- [ ] Migrations reviewed; backup and restore procedure tested.
- [ ] API, worker, DB, and Redis timeouts/limits configured.
- [ ] Observability dashboards/alerts cover errors, latency, queue, solver, and integration health.
- [ ] Load test report includes environment, data volume, p50/p95/p99, throughput, and resource use.
- [ ] No secrets or sensitive data in logs/artifacts.
- [ ] Rollback and incident contacts documented.
- [ ] Factory operator/production manager acceptance recorded.
- [ ] Machine-control/write paths remain absent and network isolation verified.
