# Project Control — Single Source of Truth

## Product
Carpet-first, multi-tenant-ready production planning and optimization decision-support software. Initial operation: one pilot company/site; data acquisition: manual + CSV/XLSX first, read-only integrations later.

## Fixed technical baseline
- Frontend: React + TypeScript (strict mode).
- Backend: Python + FastAPI + Pydantic.
- Database: PostgreSQL + SQLAlchemy 2.x + Alembic.
- Jobs: Redis-backed queue and separate worker process (choose one maintained queue library and document it in an ADR; do not mix queue systems).
- Optimization: Google OR-Tools CP-SAT.
- Deployment: containerized environments; secrets injected at runtime.
- Architecture: modular monolith; optimization worker is a process boundary, not an MVP microservice.

## Product boundaries
- Draft schedule recommendations; human approval before activation.
- No PLC commands, machine actuation, or autonomous purchasing.
- ML prediction and dynamic rescheduling only after reliable actual-production data exists.
- LLM may explain reports in a later phase; never decide or directly mutate production schedules.

## Source of truth order
1. `AGENTS.md` and `.agents/rules/` for agent behavior and invariants.
2. `docs/01_TECHNICAL_REQUIREMENTS.md` for functional scope.
3. `docs/02_DATABASE_SCHEMA.md` for data model.
4. `docs/03_OPTIMIZATION_MODEL.md` for scheduling math and constraints.
5. `docs/04_ARCHITECTURE_AND_API.md` and `docs/04_PERFORMANCE_SLOS.md` for implementation/quality targets.
6. `phases/` for execution sequence and acceptance gates.

`02a_schema_fixes.sql` and `03a_SOLVER_DECISIONS.md` take precedence over 02 and 03. Task order: `ROADMAP.md`.

If docs conflict, stop and propose an ADR; do not choose silently.

## Required development loop
Discover -> clarify assumptions -> design smallest slice -> implement -> test -> security/performance review -> update docs/checklist. One phase at a time; no skipping gates.

## Unknowns that must be discovered at the factory
Machine types/capabilities, operation routing, actual speeds, product setup/changeover times, shift calendars, unit conventions, split-lot rules, scrap/rework, downtime codes, material substitution, and ERP/MES availability. Do not fabricate these values.
