"""Standalone Dramatiq worker entrypoint (`dramatiq carpet_planner.worker.dramatiq_app`)."""

from __future__ import annotations

import dramatiq
from sqlalchemy.orm import Session, sessionmaker

from carpet_planner.worker.queue import DramatiqOptimizationQueue


def build_worker_queue(
    *,
    redis_url: str | None = None,
    broker: dramatiq.Broker | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> DramatiqOptimizationQueue:
    """Create the configured Dramatiq optimization queue without opening eager connections."""
    return DramatiqOptimizationQueue(
        broker=broker,
        redis_url=redis_url,
        session_factory=session_factory,
    )


worker_queue = build_worker_queue()
broker = worker_queue.broker
run_optimization_actor = worker_queue.actor
