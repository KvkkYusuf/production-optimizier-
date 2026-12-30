"""Optimization job queue port and Dramatiq/Redis + in-memory adapters (ADR-001)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from typing import Any, Protocol, cast
from urllib.parse import parse_qs, urlsplit

import dramatiq
from dramatiq.brokers.redis import RedisBroker
from sqlalchemy.orm import Session, sessionmaker

from carpet_planner.db.base import create_db_engine, create_session_factory
from carpet_planner.worker.optimization_worker import execute_optimization_run


class OptimizationJobQueue(Protocol):
    """Queue interface hiding Dramatiq/Redis behind a single port (ADR-001)."""

    def enqueue_run(self, run_id: uuid.UUID) -> None:
        """Schedule an optimization run asynchronously using ONLY its run_id."""
        ...


class RecordingOptimizationQueue:
    """In-memory test double recording enqueued run UUIDs without running Redis."""

    def __init__(self) -> None:
        self.enqueued_run_ids: list[uuid.UUID] = []

    def enqueue_run(self, run_id: uuid.UUID) -> None:
        self.enqueued_run_ids.append(run_id)


class InlineOptimizationQueue:
    """Synchronous queue adapter useful for deterministic single-process tests."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        runner: Callable[[sessionmaker[Session], uuid.UUID], str] = execute_optimization_run,
    ) -> None:
        self._session_factory = session_factory
        self._runner = runner
        self.enqueued_run_ids: list[uuid.UUID] = []

    def enqueue_run(self, run_id: uuid.UUID) -> None:
        self.enqueued_run_ids.append(run_id)
        self._runner(self._session_factory, run_id)


class DramatiqOptimizationQueue:
    """Dramatiq + Redis queue implementation dispatching only str(run_id) per ADR-001."""

    def __init__(
        self,
        *,
        broker: dramatiq.Broker | None = None,
        redis_url: str | None = None,
        session_factory: sessionmaker[Session] | None = None,
    ) -> None:
        if broker is not None:
            resolved_broker = broker
        else:
            url = redis_url or os.environ.get("REDIS_URL", "").strip() or "redis://localhost:6379/0"
            if os.environ.get("APP_ENV", "development").strip().lower() == "production":
                parsed = urlsplit(url)
                options = parse_qs(parsed.query)
                if (parsed.scheme != "rediss" or not parsed.password
                        or options.get("ssl_cert_reqs", ["required"]) != ["required"]
                        or options.get("ssl_check_hostname", ["true"])[0].lower() not in {"true", "1"}):
                    raise RuntimeError("Production Redis requires authenticated rediss with certificate verification.")
            broker_ctor = cast(Any, RedisBroker)
            resolved_broker = broker_ctor(url=url, socket_connect_timeout=5, socket_timeout=10)

        dramatiq.set_broker(resolved_broker)
        self.broker = resolved_broker
        self._session_factory = session_factory

        def _handle_run(run_id_str: str) -> None:
            run_uuid = uuid.UUID(run_id_str)
            factory = self._session_factory
            if factory is None:
                factory = create_session_factory(create_db_engine())
                self._session_factory = factory
            execute_optimization_run(factory, run_uuid)

        self.actor = dramatiq.actor(
            _handle_run,
            broker=resolved_broker,
            actor_name="run_optimization_actor",
            max_retries=2,
            time_limit=360_000,
        )

    def enqueue_run(self, run_id: uuid.UUID) -> None:
        """Enqueue only the opaque run_id string; never transmit PII or secrets over Redis."""
        self.actor.send(str(run_id))
