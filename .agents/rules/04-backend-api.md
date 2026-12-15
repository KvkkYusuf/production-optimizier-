---
trigger: glob
globs: "**/*.py"
description: Python backend, FastAPI, domain services, API schemas, jobs, and error-handling conventions.
---
# Backend Rules
- Use type hints, Pydantic request/response schemas, dependency injection, and explicit service-layer authorization.
- Keep route handlers thin: parse/authenticate -> call application service -> map response.
- Use consistent API envelope/error semantics; never return stack traces or internal exception details to clients.
- Use async only where it provides value; do not mix blocking DB/solver work into the event loop.
- Use SQLAlchemy 2.x patterns and Alembic migrations; no schema mutation at application startup.
- Make state transitions explicit and validated (draft -> approved -> active; do not allow invalid transitions).
- Use idempotency keys for retried import/command-like endpoints where duplicate effects are possible.
- All background jobs must have bounded retries, timeout, idempotency, correlation/run ID, and terminal failure state.
