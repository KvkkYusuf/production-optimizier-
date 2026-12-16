"""Automated PostgreSQL pg_dump / pg_restore verification drill with zero hardcoded secrets."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

_PG_IDENT_RE = re.compile(r"^[a-zA-Z0-9_]+$")


def validate_pg_identifier(value: str, label: str) -> str:
    """Validate SQL identifiers and connection args against a strict allowlist."""
    cleaned = value.strip()
    if not cleaned or len(cleaned) > 63 or not _PG_IDENT_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid PostgreSQL {label}: must match ^[a-zA-Z0-9_]+$")
    return cleaned


@dataclass(frozen=True)
class PgTarget:
    """Target invocation mode (Docker container or direct local client tools)."""

    user: str
    container: str | None = None
    host: str = "127.0.0.1"
    port: int = 5432

    def _base_cmd(self, binary: str, extra: list[str]) -> list[str]:
        if self.container is not None:
            return ["docker", "exec", "-i", self.container, binary, "-U", self.user, *extra]
        return [
            binary,
            "-h",
            self.host,
            "-p",
            str(self.port),
            "-U",
            self.user,
            *extra,
        ]

    def run(
        self,
        binary: str,
        args: list[str],
        *,
        stdin_bytes: bytes | None = None,
    ) -> bytes:
        cmd = self._base_cmd(binary, args)
        proc = subprocess.run(
            cmd,
            input=stdin_bytes,
            capture_output=True,
            check=False,
            env=os.environ.copy(),
        )
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"{binary} failed (exit {proc.returncode}): {err}")
        return proc.stdout


def _query_scalar_lines(target: PgTarget, database: str, sql: str) -> list[str]:
    out = target.run(
        "psql",
        ["-d", database, "-v", "ON_ERROR_STOP=1", "-t", "-A", "-c", sql],
    )
    text = out.decode("utf-8", errors="strict")
    return [line.strip() for line in text.splitlines() if line.strip()]


def _collect_db_state(target: PgTarget, database: str) -> tuple[str | None, dict[str, int]]:
    tables_raw = _query_scalar_lines(
        target,
        database,
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' ORDER BY table_name;",
    )
    tables = [validate_pg_identifier(t, "table_name") for t in tables_raw]

    alembic_ver: str | None = None
    if "alembic_version" in tables:
        ver_lines = _query_scalar_lines(
            target, database, "SELECT version_num FROM alembic_version;"
        )
        alembic_ver = ver_lines[0] if ver_lines else None

    counts: dict[str, int] = {}
    for table_name in tables:
        cnt_lines = _query_scalar_lines(
            target, database, f'SELECT COUNT(*) FROM "{table_name}";'
        )
        counts[table_name] = int(cnt_lines[0])
    return alembic_ver, counts


def run_backup_restore_drill(
    *,
    target: PgTarget,
    source_db: str,
    restore_db: str,
) -> dict[str, object]:
    """Dump source_db, restore into temporary restore_db, compare schema and row counts."""
    start = time.monotonic()
    src_db = validate_pg_identifier(source_db, "source database")
    dst_db = validate_pg_identifier(restore_db, "restore database")
    if src_db == dst_db:
        raise ValueError("restore_db must differ from source_db")

    src_alembic, src_counts = _collect_db_state(target, src_db)
    dump_bytes = target.run(
        "pg_dump",
        ["--format=custom", "--no-owner", "--no-privileges", "-d", src_db],
    )
    dump_sha256 = hashlib.sha256(dump_bytes).hexdigest()

    with tempfile.TemporaryDirectory(prefix="carpet_drill_") as tmp_dir:
        temp_path = Path(tmp_dir) / "backup.dump"
        temp_path.write_bytes(dump_bytes)
        try:
            target.run(
                "psql",
                [
                    "-d",
                    "postgres",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-c",
                    f'DROP DATABASE IF EXISTS "{dst_db}";',
                ],
            )
            target.run(
                "psql",
                [
                    "-d",
                    "postgres",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-c",
                    f'CREATE DATABASE "{dst_db}" OWNER "{target.user}";',
                ],
            )

            target.run(
                "pg_restore",
                ["--no-owner", "--no-privileges", "--exit-on-error", "-d", dst_db],
                stdin_bytes=temp_path.read_bytes(),
            )

            dst_alembic, dst_counts = _collect_db_state(target, dst_db)
            if src_alembic != dst_alembic:
                raise RuntimeError(
                    f"Alembic version mismatch after restore: {src_alembic!r} != {dst_alembic!r}"
                )
            if src_counts != dst_counts:
                raise RuntimeError(
                    f"Table row-count mismatch after restore: {src_counts!r} != {dst_counts!r}"
                )

            elapsed = round(time.monotonic() - start, 3)
            return {
                "status": "passed",
                "source_db": src_db,
                "restore_db": dst_db,
                "alembic_version": src_alembic,
                "table_count": len(src_counts),
                "verified_row_counts": src_counts,
                "dump_bytes": len(dump_bytes),
                "dump_sha256": dump_sha256,
                "elapsed_seconds": elapsed,
            }
        finally:
            terminate_sql = (
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                f"WHERE datname = '{dst_db}' AND pid <> pg_backend_pid();"
            )
            try:
                target.run("psql", ["-d", "postgres", "-c", terminate_sql])
                target.run(
                    "psql",
                    ["-d", "postgres", "-c", f'DROP DATABASE IF EXISTS "{dst_db}";'],
                )
            except (RuntimeError, OSError) as cleanup_exc:
                print(
                    f"Warning: temporary restore database cleanup issue: {cleanup_exc}",
                    file=sys.stderr,
                )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PostgreSQL backup and restore drill verifier")
    parser.add_argument("--user", required=True, help="PostgreSQL user name")
    parser.add_argument("--db", required=True, help="Source database name")
    parser.add_argument("--restore-db", default=None, help="Temporary restore database name")
    parser.add_argument("--container", default=None, help="Optional Docker container name")
    parser.add_argument("--host", default="127.0.0.1", help="PostgreSQL host (local mode)")
    parser.add_argument("--port", type=int, default=5432, help="PostgreSQL port (local mode)")
    args = parser.parse_args(argv)

    user = validate_pg_identifier(args.user, "user")
    source_db = validate_pg_identifier(args.db, "database")
    restore_db = (
        validate_pg_identifier(args.restore_db, "restore database")
        if args.restore_db
        else f"{source_db}_restore_drill"
    )
    container = args.container.strip() if args.container else None
    target = PgTarget(user=user, container=container, host=args.host, port=args.port)

    try:
        report = run_backup_restore_drill(
            target=target,
            source_db=source_db,
            restore_db=restore_db,
        )
    except (RuntimeError, ValueError, OSError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, indent=2), file=sys.stderr)
        return 1

    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
