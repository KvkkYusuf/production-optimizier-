---
trigger: model_decision
description: Apply when adding features, changing behavior, reviewing code, migrations, authorization, or preparing a release.
---
# Testing and Quality Rules
- Add unit tests for domain rules; integration tests for API/DB/queue; end-to-end tests for critical user journeys.
- Every authorization-sensitive feature needs allowed and denied tests, including cross-tenant/site cases.
- Every bug fix gets a regression test. Every migration gets upgrade and rollback/compatibility coverage where feasible.
- Use synthetic fixtures; never copy real customer/factory data into tests, logs, screenshots, or commits.
- Test boundaries and failures: invalid input, duplicate requests, stale versions, timeout, worker crash, retry, partial import, and solver infeasibility.
- Run formatter, linter, type checker, focused tests, and full suite as applicable. Report exact commands and results; never claim tests passed if not run.
