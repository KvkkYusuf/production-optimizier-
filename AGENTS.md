# Project Agent Contract

## Mission
Build a secure, auditable production-planning decision-support system, starting with carpet manufacturing. Optimize schedules; do not control machinery.

## Read before changing code (token budget)
1. `STATE.md`
2. Only the active task card in `ROADMAP.md`
3. Only the files/sections listed on that card. Do not load whole `docs/` or other phases.
4. `docs/02a_schema_fixes.sql` and `docs/03a_SOLVER_DECISIONS.md` override docs 02/03 on conflict.
At the end of a session update `STATE.md` (max 30 lines).

## Non-negotiable invariants
- Modular monolith: React + TypeScript UI, FastAPI + Python API, PostgreSQL, Redis-backed background jobs, OR-Tools CP-SAT optimization worker. Do not add microservices without an approved ADR.
- Tenant and site isolation is enforced server-side on every read/write; never trust tenant/site IDs supplied by the client.
- No secrets in source, prompts, logs, fixtures, screenshots, or committed `.env` files.
- Validate all external input at boundaries. Use parameterized SQL/ORM; never build SQL from user strings.
- All critical mutations are authorized, transactional, auditable, and attributable to a user/service.
- Optimization is asynchronous, reproducible from an immutable input snapshot, bounded by a time limit, and produces a draft only. Human approval is required before activation.
- Never issue PLC commands or machine-control writes. Industrial integrations are read-only in this product scope.
- No silent assumptions for missing production data; return validation issues and data-quality warnings.
- Use UTC for persisted timestamps; convert using the site's configured IANA timezone at UI and planning boundaries.
- Add/update tests with every behavior change. Do not claim completion while tests, migrations, lint, or type checks fail.

Exception: `docs/adr/ADR-003-demo-mode.md` (once accepted) defines the local synthetic-data demo stage.

## Working protocol
- Inspect repository state before editing. Preserve user changes; do not overwrite unrelated files.
- Work one small vertical slice at a time. State assumptions and identify unknown factory rules; do not invent machine speeds, routes, capacities, or setup times.
- Before coding: summarize scope, files likely affected, data/API changes, risks, and tests.
- After coding: run focused tests, then relevant full checks; inspect diff; update docs and phase checklist.
- Ask before destructive migrations, production data changes, external integrations, deployment, or any action that could affect factory operations.
- Keep code and documentation concise. Prefer linking to detailed docs over copying long policy text into prompts.

## Definition of done
A task is done only when acceptance criteria pass, tests cover success/failure/authorization paths, migrations are reversible or have a documented rollback, logs contain no sensitive data, docs are updated, and no known security/performance regression remains.
