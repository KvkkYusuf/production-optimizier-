---
trigger: always_on
description: Mandatory application, API, tenant-isolation, privacy, file-upload, and operational security controls.
---
# Security Rules
- Apply deny-by-default authorization. Authentication is not authorization; check role AND company/site scope in every service operation.
- Derive tenant scope from the authenticated principal. Reject or ignore client-supplied tenant identifiers unless independently authorized.
- Use Argon2id password hashing; use a maintained auth/session implementation. Prefer secure, HttpOnly, SameSite cookies for browser sessions; protect state-changing requests against CSRF. Never store long-lived bearer tokens in localStorage.
- Require TLS in deployed environments; configure HSTS, secure cookies, restrictive CORS, CSP, frame protections, and security headers.
- Validate inputs with typed schemas, length/range limits, allowlists, and business rules. Parameterize all database access.
- Protect against IDOR/BOLA, mass assignment, privilege escalation, CSRF, XSS, SSRF, injection, brute force, and insecure direct object references.
- Secrets only from environment/secret manager; commit `.env.example` with placeholders only. Rotate compromised secrets; never print them.
- Rate-limit login, password reset, imports, exports, and expensive optimization endpoints. Use generic auth errors and bounded retries.
- File imports: allowlist CSV/XLSX only; enforce size/row limits; validate MIME and actual content; reject macros/formulas where not needed; parse in isolation; never execute uploaded content; scan where infrastructure supports it.
- Audit security-sensitive events and critical business changes. Logs must redact passwords, tokens, secrets, personal data, and raw uploaded content.
- Use least-privilege DB/app/worker accounts. Worker must not have unnecessary auth/admin capabilities.
- Add tests proving cross-tenant and cross-site access is denied, including list/detail/update/export/background-job paths.
- No PLC write/control channel. OT connections are read-only and isolated behind a gateway; do not expose OT network to public internet.
- For vulnerability or dependency findings, assess severity and fix/block release for critical/high exploitable issues.
