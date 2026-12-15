---
trigger: always_on
description: Core architecture boundaries and domain invariants for this production-planning application.
---
# Architecture Rules
- Keep a modular monolith. Modules: auth, tenancy, master_data, orders, inventory, calendars, planning, optimization, execution, analytics, integrations, audit.
- Enforce dependency direction: API/routes -> application services -> domain; infrastructure implements ports. Domain code must not depend on FastAPI, SQLAlchemy sessions, Redis, or UI.
- Keep optimization worker isolated as a background process/package, not a separate independently deployed microservice in MVP.
- Use explicit DTO/schema boundaries; never expose ORM entities directly.
- Every domain entity belongs to a company and, where applicable, a site. Scope queries and uniqueness constraints accordingly.
- Record architecture changes in `docs/adr/` before implementing material deviations.
- Do not introduce LLM decision-making into scheduling. Deterministic constraints and OR-Tools own the schedule.
