"""Explicit dedicated-database provisioning; never invoked on application startup.

Run create using a DB administrator before migrating as carpet_migration; run
grants after migrations. Passwords and administrator URL are environment-only.
"""
from __future__ import annotations

import argparse
import os
from urllib.parse import parse_qs, urlsplit

import psycopg
from psycopg import sql

ROLES = {
    "carpet_migration": "DB_MIGRATION_PASSWORD",
    "carpet_api": "DB_API_PASSWORD",
    "carpet_worker": "DB_WORKER_PASSWORD",
}
WORKER_READ = (
    "sites", "users", "user_sites", "orders", "order_lines", "products", "product_operations",
    "operations", "machines", "machine_groups", "machine_capabilities", "machine_shifts",
    "shifts", "setup_transitions", "machine_calendar_events", "holidays",
    "ml_model_versions", "production_actuals", "production_plans", "plan_assignments",
    "optimization_runs",
)


def provision(conn: psycopg.Connection, phase: str) -> None:
    database = conn.info.dbname
    with conn.cursor() as cur:
        if phase == "create":
            passwords = {role: os.environ.get(key, "") for role, key in ROLES.items()}
            if min(map(len, passwords.values())) < 20 or len(set(passwords.values())) != len(ROLES):
                raise ValueError("Use three distinct passwords of at least 20 characters.")
            cur.execute("SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)", (list(ROLES),))
            if cur.fetchall():
                raise ValueError("A requested role already exists; review roles manually, no role changed.")
            for name, password in passwords.items():
                cur.execute(sql.SQL(
                    "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                    "NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD {}"
                ).format(sql.Identifier(name), sql.Literal(password)))
            cur.execute(sql.SQL("REVOKE CONNECT, TEMPORARY ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database)))
            cur.execute(sql.SQL("GRANT CONNECT, CREATE ON DATABASE {} TO carpet_migration").format(sql.Identifier(database)))
            cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO carpet_api, carpet_worker").format(sql.Identifier(database)))
            cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            cur.execute("GRANT USAGE, CREATE ON SCHEMA public TO carpet_migration")
            cur.execute("GRANT USAGE ON SCHEMA public TO carpet_api, carpet_worker")
        elif phase == "grants":
            # No blanket future/default privileges: migrations must be reviewed and re-granted.
            cur.execute("""
                SELECT tablename FROM pg_tables WHERE schemaname='public'
                  AND tablename NOT IN ('alembic_version','audit_logs')
                  AND tableowner='carpet_migration'
            """)
            tables = [row[0] for row in cur.fetchall()]
            if not tables or not set(WORKER_READ).issubset(tables):
                raise ValueError("Expected migrated tables owned by carpet_migration are missing.")
            for table in tables:
                cur.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.{} TO carpet_api").format(sql.Identifier(table)))
            cur.execute("GRANT SELECT, INSERT ON TABLE public.audit_logs TO carpet_api")
            cur.execute("GRANT USAGE ON SEQUENCE public.audit_logs_id_seq TO carpet_api, carpet_worker")
            for table in WORKER_READ:
                cur.execute(sql.SQL("GRANT SELECT ON TABLE public.{} TO carpet_worker").format(sql.Identifier(table)))
            cur.execute("GRANT INSERT ON TABLE public.production_plans, public.plan_assignments, public.audit_logs TO carpet_worker")
            cur.execute("GRANT SELECT (id, created_at) ON TABLE public.audit_logs TO carpet_worker")
            cur.execute("GRANT UPDATE ON TABLE public.optimization_runs TO carpet_worker")
            # SELECT FOR UPDATE of site serializes plan version creation; only one
            # column's UPDATE grant is required for this lock, not site-wide DML.
            cur.execute("GRANT UPDATE (id) ON TABLE public.sites TO carpet_worker")
        else:
            raise ValueError("Unsupported provisioning phase")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("create", "grants"))
    parser.add_argument("--dedicated-database", action="store_true", required=True)
    args = parser.parse_args()
    raw = os.environ.get("DB_ADMIN_URL", "")
    if not raw:
        raise ValueError("DB_ADMIN_URL is required")
    parsed = urlsplit(raw)
    if os.environ.get("APP_ENV", "").lower() == "production" and (
        parsed.scheme != "postgresql" or parse_qs(parsed.query).get("sslmode") != ["verify-full"]
        or not parse_qs(parsed.query).get("sslrootcert") or not parsed.password
    ):
        raise ValueError("Administrator URL must use verify-full TLS.")
    try:
        with psycopg.connect(raw, connect_timeout=5) as conn:
            provision(conn, args.phase)
    except psycopg.Error:
        print("DB role provisioning failed; inspect private database diagnostics.")
        return 1
    print(f"DB role provisioning {args.phase}: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
