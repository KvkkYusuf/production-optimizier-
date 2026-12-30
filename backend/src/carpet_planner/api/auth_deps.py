"""FastAPI dependencies for database sessions, cookie auth, and CSRF enforcement."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from threading import Lock
from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session, sessionmaker

from carpet_planner.auth.rate_limiter import LoginRateLimiter, ScopedRateLimiter
from carpet_planner.auth.rbac import Principal
from carpet_planner.auth.service import AuthSettings, resolve_session_principal
from carpet_planner.auth.tokens import verify_csrf_token
from carpet_planner.db.base import create_db_engine, create_session_factory
from carpet_planner.worker.queue import DramatiqOptimizationQueue, OptimizationJobQueue

_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def get_auth_settings(request: Request) -> AuthSettings:
    """Retrieve AuthSettings stored on FastAPI application state."""
    return cast(AuthSettings, request.app.state.auth_settings)


def get_rate_limiter(request: Request) -> LoginRateLimiter:
    """Retrieve LoginRateLimiter stored on FastAPI application state."""
    return cast(LoginRateLimiter, request.app.state.rate_limiter)


def get_import_rate_limiter(request: Request) -> ScopedRateLimiter:
    """Retrieve ScopedRateLimiter for import endpoints from FastAPI application state."""
    return cast(ScopedRateLimiter, request.app.state.import_rate_limiter)


def get_optimization_rate_limiter(request: Request) -> ScopedRateLimiter:
    """Retrieve ScopedRateLimiter for optimization endpoints from FastAPI application state."""
    return cast(ScopedRateLimiter, request.app.state.optimization_rate_limiter)


def get_optimization_queue(request: Request) -> OptimizationJobQueue:
    """Return configured optimization queue adapter, initializing Dramatiq lazily if needed."""
    queue = cast(OptimizationJobQueue | None, request.app.state.optimization_queue)
    if queue is None:
        factory = cast(sessionmaker[Session] | None, request.app.state.session_factory)
        queue = DramatiqOptimizationQueue(session_factory=factory)
        request.app.state.optimization_queue = queue
    return queue


def get_or_create_session_factory(request: Request) -> sessionmaker[Session]:
    factory = cast(sessionmaker[Session] | None, request.app.state.session_factory)
    if factory is None:
        lock = cast(Lock, request.app.state.session_factory_lock)
        with lock:
            factory = cast(sessionmaker[Session] | None, request.app.state.session_factory)
            if factory is None:
                factory = create_session_factory(create_db_engine())
                request.app.state.session_factory = factory
    return factory


@contextmanager
def request_db(request: Request) -> Generator[Session, None, None]:
    """Own a bounded session in the calling thread; close before response delivery."""
    try:
        factory = get_or_create_session_factory(request)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Database is not configured") from exc
    with factory() as session:
        yield session


def get_db(request: Request) -> Generator[Session, None, None]:
    """Yield one session per dependency-managed request."""
    with request_db(request) as session:
        yield session


DbSession = Annotated[Session, Depends(get_db, scope="function")]


def get_current_principal(
    request: Request,
    db: DbSession,
) -> Principal:
    """Authenticate caller exclusively via HttpOnly session cookie (never query string)."""
    settings = get_auth_settings(request)
    raw_token = request.cookies.get(settings.cookie_name)
    if not raw_token:
        raise HTTPException(status_code=401, detail="Authentication required")

    principal = resolve_session_principal(db, raw_token=raw_token)
    if principal is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return principal


CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]


def require_csrf(
    request: Request,
    principal: CurrentPrincipal,
) -> Principal:
    """Validate Origin (if present) and HMAC CSRF token on unsafe state-changing requests."""
    if request.method in _UNSAFE_METHODS:
        settings = get_auth_settings(request)
        origin = request.headers.get("Origin")
        if origin is not None and origin not in settings.allowed_origins:
            raise HTTPException(status_code=403, detail="Invalid origin")

        provided_csrf = request.headers.get("X-CSRF-Token")
        if not verify_csrf_token(
            settings.csrf_secret,
            principal.session_token_hash,
            provided_csrf,
        ):
            raise HTTPException(status_code=403, detail="CSRF validation failed")

    return principal


CsrfProtectedPrincipal = Annotated[Principal, Depends(require_csrf)]
