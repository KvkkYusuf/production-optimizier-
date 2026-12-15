# Security Baseline and Threat Model

## 1. Security objectives
Protect factory production data, customer/order information, user identities, schedule integrity, and OT network boundaries. Security is a release requirement, not a final-phase task.

## 2. Trust boundaries and threats
| Boundary / asset | Main threats | Required controls |
|---|---|---|
| Browser -> API | XSS, CSRF, stolen session, brute force | HttpOnly/Secure/SameSite cookies, CSRF defense, CSP, rate limits, TLS |
| User -> tenant/site data | IDOR/BOLA, tenant leakage, privilege escalation | server-derived scope, RBAC + site scope, deny-by-default, negative tests |
| API -> PostgreSQL | SQL injection, overbroad DB role, data corruption | ORM/parameterized SQL, least privilege, constraints, transactions, backups |
| Upload/import -> DB | malicious file, formula payload, memory exhaustion, duplicate import | type/content allowlist, size/row caps, parser isolation, preview, transaction, idempotency |
| API -> worker/Redis | forged jobs, replay, queue exhaustion, unsafe payload | private network, auth/ACL, schema validation, bounded concurrency/timeouts |
| OT gateway -> platform | compromised gateway, spoofed telemetry, lateral movement | read-only accounts, segmentation/DMZ, cert validation, allowlists, source provenance |
| Logs/backups | secret leakage, unauthorized access, ransomware | redaction, encryption, access control, retention, restore drills |

## 3. Identity and authorization
- Password hashing: Argon2id with maintained library defaults; rehash when parameters change.
- Browser auth: secure server-managed session or short-lived access + rotating refresh cookie. Prefer HttpOnly, Secure, SameSite cookies; implement CSRF token/origin checks for unsafe methods.
- No access/refresh token in localStorage/sessionStorage. Never put tokens in query strings.
- Authorization policy: role + company + site + resource relationship. Every object lookup and background job re-checks scope.
- Roles: system admin, production manager, planner, inventory, operator, maintenance, viewer. Apply least privilege; separate approval permission from plan creation.
- Login, reset, invite, import, export, and solver endpoints receive rate/abuse limits.

## 4. Data protection
- TLS in transit; encrypted disks/backups in deployed environments.
- Secrets from deployment secret store/environment; `.env` ignored; `.env.example` placeholders only.
- Minimize personal data. Never log credentials, tokens, full uploaded sheets, or unnecessary customer data.
- Define retention/deletion policy before production onboarding. Audit records must be tamper-resistant and access-controlled.
- Separate dev/test/prod data; use synthetic data outside approved production environments.

## 5. API and application controls
- Pydantic validation at every external boundary; strict enum/range/length checks.
- Parameterized SQL only; no raw string interpolation for SQL, shell commands, or file paths.
- CORS allowlist; security headers; CSP; HSTS in production; safe error responses.
- Prevent mass assignment: request DTOs expose only writable fields.
- Use optimistic concurrency/version checks for plans, orders, inventory, and approvals.
- Exports require authorization and bounded scope; avoid public file URLs.

## 6. Import security
- CSV/XLSX only in MVP; enforce byte, row, column, cell-length, and processing-time limits.
- Verify extension, MIME, and file signature/structure; reject encrypted or malformed files unless explicitly supported.
- Treat spreadsheet formula cells as untrusted; do not evaluate formulas. Neutralize formula injection in CSV exports.
- Parse in a constrained worker; no macros, scripts, external links, or arbitrary path extraction.
- Preview validation errors; commit accepted rows atomically or with explicitly documented partial-acceptance semantics.

## 7. OT/IT boundary
- Platform is read-only to PLC/SCADA in all planned phases. No write API, control topic, or remote actuation path.
- OT network is segmented; gateway resides in a controlled zone; only allowlisted outbound data flows.
- Use unique per-site credentials/certificates, rotate them, and monitor gateway health.
- Reject telemetry with invalid source, unit, timestamp, quality, or impossible range; preserve provenance.

## 8. Security verification
- Unit/integration tests for every role and site boundary.
- Explicit cross-tenant tests for list, detail, update, delete, import, export, reports, websocket/event streams (if added), and worker jobs.
- Dependency and container scanning in CI; secret scanning; static analysis.
- Threat-model review before auth, import, export, integration, and deployment milestones.
- Before pilot: backup restore test, incident/credential rotation procedure, access review, and penetration test or documented security assessment.

## 9. Security incident response
Contain affected credentials/integration, isolate affected tenant/site or gateway, preserve audit/log evidence, assess data exposure, rotate secrets, restore from verified backup if needed, notify stakeholders per applicable obligations, and document corrective actions. Do not delete evidence during response.
