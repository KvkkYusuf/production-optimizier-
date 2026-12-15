---
trigger: glob
globs: "**/*model*.py, **/models/**/*.py, **/migrations/**/*.py, **/*.sql"
description: PostgreSQL schema, SQLAlchemy models, constraints, indexes, and migration safety.
---
# Database Rules
- PostgreSQL is the source of truth. Use UUID primary keys, explicit FK constraints, appropriate numeric precision, and timezone-aware timestamps.
- Add company/site scope to business records; enforce scoped uniqueness with composite constraints where appropriate.
- Use CHECK constraints for valid ranges/status invariants when practical; never rely only on frontend validation.
- Store quantities with explicit units; never compare or aggregate incompatible units. Use Decimal/Numeric for quantities and costs.
- Keep immutable audit and optimization input snapshots. Version production routes and key planning assumptions.
- Migrations must be reviewed, tested against representative data, and use expand/contract for risky changes. Avoid destructive migration without explicit approval and rollback plan.
- Add indexes based on query plans; consider composite indexes starting with tenant/site scope.
- Do not store secrets or unnecessary personal data in database fields or audit payloads.
