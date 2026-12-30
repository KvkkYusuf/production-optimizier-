"""SQLAlchemy 2.x engine, session factory, naming conventions, and declarative base."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, MetaData, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base for all PostgreSQL ORM models."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _parse_bounded_int(env_name: str, default: int, *, min_val: int, max_val: int) -> int:
    raw = os.environ.get(env_name, "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError as exc:
        raise ValueError(f"{env_name} must be an integer between {min_val} and {max_val}.") from exc
    if parsed < min_val or parsed > max_val:
        raise ValueError(f"{env_name} must be between {min_val} and {max_val}, got {parsed}.")
    return parsed


@dataclass(frozen=True)
class DbPoolConfig:
    """Bounded connection pool and statement timeout configuration for PostgreSQL."""

    pool_size: int = 5
    max_overflow: int = 10
    pool_timeout_seconds: int = 15
    pool_recycle_seconds: int = 1800
    statement_timeout_ms: int = 15000
    idle_in_transaction_timeout_ms: int = 30000

    @classmethod
    def from_env(cls) -> DbPoolConfig:
        """Load and validate database pool and timeout settings from environment variables."""
        return cls(
            pool_size=_parse_bounded_int("DB_POOL_SIZE", 5, min_val=1, max_val=50),
            max_overflow=_parse_bounded_int("DB_MAX_OVERFLOW", 10, min_val=0, max_val=50),
            pool_timeout_seconds=_parse_bounded_int(
                "DB_POOL_TIMEOUT_SECONDS", 15, min_val=1, max_val=60
            ),
            pool_recycle_seconds=_parse_bounded_int(
                "DB_POOL_RECYCLE_SECONDS", 1800, min_val=60, max_val=86400
            ),
            statement_timeout_ms=_parse_bounded_int(
                "DB_STATEMENT_TIMEOUT_MS", 15000, min_val=1000, max_val=120000
            ),
            idle_in_transaction_timeout_ms=_parse_bounded_int(
                "DB_IDLE_TX_TIMEOUT_MS", 30000, min_val=1000, max_val=120000
            ),
        )


def get_database_url() -> str:
    """Resolve database connection URL strictly from the ``DATABASE_URL`` environment variable."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL environment variable is not set.")
    return url


def create_db_engine(
    database_url: str | None = None,
    *,
    pool_config: DbPoolConfig | None = None,
) -> Engine:
    """Create a SQLAlchemy engine with connection pre-ping, bounded pool, and timeouts."""
    url = database_url if database_url is not None else get_database_url()
    if os.environ.get("APP_ENV", "development").strip().lower() == "production":
        parsed = make_url(url)
        if (parsed.get_backend_name() != "postgresql" or parsed.query.get("sslmode") != "verify-full"
                or not parsed.query.get("sslrootcert") or not parsed.password):
            raise RuntimeError("Production database requires a password and sslmode=verify-full with sslrootcert.")
    cfg = pool_config if pool_config is not None else DbPoolConfig.from_env()
    kwargs: dict[str, Any] = {
        "pool_pre_ping": True,
        "pool_size": cfg.pool_size,
        "max_overflow": cfg.max_overflow,
        "pool_timeout": cfg.pool_timeout_seconds,
        "pool_recycle": cfg.pool_recycle_seconds,
    }
    if url.startswith("postgresql"):
        kwargs["connect_args"] = {
            "connect_timeout": 5,
            "options": (
                f"-c statement_timeout={cfg.statement_timeout_ms} "
                f"-c idle_in_transaction_session_timeout={cfg.idle_in_transaction_timeout_ms}"
            )
        }
    return create_engine(url, **kwargs)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a configured SQLAlchemy session factory."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
