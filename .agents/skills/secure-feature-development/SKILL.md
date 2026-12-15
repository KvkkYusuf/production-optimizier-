---
name: secure-feature-development
description: Secure design checklist. Use for auth, authorization, imports/exports, user data, integrations and other sensitive workflows.
---
# Secure Feature Development Skill

Use for authentication, authorization, imports/exports, user data, integrations, and sensitive workflows.

1. Identify assets, actors, trust boundaries, and abuse cases.
2. Define server-side authorization policy including tenant/site/resource scope.
3. Define input schema, limits, state transitions, audit event, and failure behavior.
4. Implement least privilege and safe defaults; do not expose secrets or raw internal errors.
5. Add positive and negative tests, especially cross-tenant/site denial and retry/idempotency behavior.
6. Inspect logs and outputs for sensitive data; verify rate/time/size limits.
7. Update `docs/04_SECURITY_BASELINE.md` if the control or threat model changes.
