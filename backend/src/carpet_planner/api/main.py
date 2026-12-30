"""FastAPI application factory, health/readiness endpoints, observability, and API routers."""

from __future__ import annotations

import logging
import os
import time
from threading import Lock
from typing import Literal, cast

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.base import RequestResponseEndpoint

from carpet_planner import __version__
from carpet_planner.api.auth_deps import get_or_create_session_factory
from carpet_planner.api.auth_routes import router as auth_router
from carpet_planner.api.demo_service import (
    get_demo_dataset_summary,
    run_demo_comparison,
    run_demo_reschedule,
)
from carpet_planner.api.execution_routes import router as execution_router
from carpet_planner.api.import_routes import router as import_router
from carpet_planner.api.integration_routes import router as integration_router
from carpet_planner.api.inventory_routes import router as inventory_router
from carpet_planner.api.master_data_routes import router as master_data_router
from carpet_planner.api.ml_routes import router as ml_router
from carpet_planner.api.ops_routes import router as ops_router
from carpet_planner.api.optimization_routes import router as optimization_router
from carpet_planner.api.plan_routes import router as plan_router
from carpet_planner.api.rescheduling_routes import router as rescheduling_router
from carpet_planner.api.resource_routes import router as resource_router
from carpet_planner.api.schemas import (
    DemoCompareRequest,
    DemoCompareResponse,
    DemoDatasetSummaryResponse,
    DemoRescheduleRequest,
    DemoRescheduleResponse,
)
from carpet_planner.auth.rate_limiter import LoginRateLimiter, ScopedRateLimiter
from carpet_planner.auth.redis_rate_limiter import (
    RateLimitBackendUnavailable,
    RedisLoginRateLimiter,
    RedisRateLimitBackend,
    RedisScopedRateLimiter,
)
from carpet_planner.auth.service import AuthSettings
from carpet_planner.observability.metrics import (
    RuntimeMetricsCollector,
    format_structured_request_log,
    sanitize_request_id,
)
from carpet_planner.worker.queue import OptimizationJobQueue

_HTTP_LOGGER = logging.getLogger("carpet_planner.http")


class HealthResponse(BaseModel):
    """Liveness health check response schema."""

    status: Literal["ok"]
    mode: Literal["demo", "pilot"]
    version: str
    data_disclaimer: str
    demo_enabled: bool


class ReadinessResponse(BaseModel):
    """Readiness probe response verifying configured PostgreSQL connectivity."""

    status: Literal["ready", "demo_only", "degraded"]
    mode: Literal["pilot", "demo"]
    database: Literal["ok", "not_configured", "error"]
    redis: Literal["ok", "not_checked", "error"] = "not_checked"
    version: str


def create_app(
    *,
    session_factory: sessionmaker[Session] | None = None,
    auth_settings: AuthSettings | None = None,
    rate_limiter: LoginRateLimiter | None = None,
    import_rate_limiter: ScopedRateLimiter | None = None,
    optimization_queue: OptimizationJobQueue | None = None,
    optimization_rate_limiter: ScopedRateLimiter | None = None,
    metrics_collector: RuntimeMetricsCollector | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = auth_settings if auth_settings is not None else AuthSettings.from_env()
    demo_enabled = os.environ.get("APP_ENV", "development").strip().lower() != "production"
    shared_limiter = None if demo_enabled else RedisRateLimitBackend(resolved_settings.csrf_secret)
    resolved_limiter = rate_limiter if rate_limiter is not None else (
        RedisLoginRateLimiter(shared_limiter) if shared_limiter else LoginRateLimiter()
    )
    resolved_import_limiter = import_rate_limiter if import_rate_limiter is not None else (
        RedisScopedRateLimiter(shared_limiter, "import", max_requests=30)
        if shared_limiter else ScopedRateLimiter()
    )
    resolved_opt_limiter = optimization_rate_limiter if optimization_rate_limiter is not None else (
        RedisScopedRateLimiter(shared_limiter, "optimization", max_requests=20)
        if shared_limiter else ScopedRateLimiter(max_requests=20, window_seconds=300)
    )
    resolved_metrics = (
        metrics_collector if metrics_collector is not None else RuntimeMetricsCollector()
    )

    application = FastAPI(title="Carpet Production Optimizer", version=__version__)
    application.state.session_factory = session_factory
    application.state.session_factory_lock = Lock()
    application.state.auth_settings = resolved_settings
    application.state.rate_limiter = resolved_limiter
    application.state.import_rate_limiter = resolved_import_limiter
    application.state.optimization_queue = optimization_queue
    application.state.optimization_rate_limiter = resolved_opt_limiter
    application.state.metrics = resolved_metrics

    @application.exception_handler(RateLimitBackendUnavailable)
    async def rate_limit_unavailable(_request: Request, _exc: RateLimitBackendUnavailable) -> JSONResponse:
        return JSONResponse(
            status_code=503, content={"detail": "Rate limit service unavailable"},
            headers={"Retry-After": "5", "Cache-Control": "no-store"},
        )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_settings.allowed_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token", "X-Request-ID", "Idempotency-Key"],
        expose_headers=["X-Next-Offset", "X-Idempotent-Replay", "Retry-After", "Server-Timing"],
    )

    @application.middleware("http")
    async def attach_security_and_observability(
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        request_id = sanitize_request_id(request.headers.get("X-Request-ID"))
        request.state.request_id = request_id
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
        except Exception:
            duration_ms = (time.perf_counter() - started) * 1000.0
            route = request.scope.get("route")
            route_template = (
                getattr(route, "path", "__unmatched__") if route is not None else "__unmatched__"
            )
            resolved_metrics.record(
                request.method,
                str(route_template),
                500,
                duration_ms,
                request_id=request_id,
            )
            _HTTP_LOGGER.error(
                format_structured_request_log(
                    request_id=request_id,
                    method=request.method,
                    path=request.url.path,
                    status_code=500,
                    duration_ms=duration_ms,
                )
            )
            raise

        duration_ms = (time.perf_counter() - started) * 1000.0
        route = request.scope.get("route")
        route_template = (
            getattr(route, "path", "__unmatched__") if route is not None else "__unmatched__"
        )
        resolved_metrics.record(
            request.method,
            str(route_template),
            status_code,
            duration_ms,
            request_id=request_id,
        )
        _HTTP_LOGGER.info(
            format_structured_request_log(
                request_id=request_id,
                method=request.method,
                path=request.url.path,
                status_code=status_code,
                duration_ms=duration_ms,
            )
        )

        response.headers["X-Request-ID"] = request_id
        response.headers["Server-Timing"] = f"app;dur={duration_ms:.3f}"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        if resolved_settings.cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path.startswith("/api/") or request.url.path.startswith("/health"):
            response.headers["Cache-Control"] = "no-store"
        return response

    application.include_router(auth_router)
    application.include_router(import_router)
    application.include_router(optimization_router)
    application.include_router(plan_router)
    application.include_router(resource_router)
    application.include_router(ops_router)
    application.include_router(execution_router)
    application.include_router(inventory_router)
    application.include_router(rescheduling_router)
    application.include_router(integration_router)
    application.include_router(ml_router)
    application.include_router(master_data_router)

    @application.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        is_pilot = not demo_enabled or application.state.session_factory is not None or bool(
            os.environ.get("DATABASE_URL", "").strip()
        )
        if is_pilot:
            return HealthResponse(
                status="ok",
                mode="pilot",
                version=__version__,
                demo_enabled=demo_enabled,
                data_disclaimer=(
                    "Pilot ortamı — doğrulanmamış sentetik veriler üretim kararı için kullanılmaz"
                ),
            )
        return HealthResponse(
            status="ok",
            mode="demo",
            version=__version__,
            data_disclaimer="Demo verisi — gerçek fabrika verisi değildir",
            demo_enabled=demo_enabled,
        )

    @application.get("/health/ready", response_model=ReadinessResponse)
    def health_ready(request: Request) -> ReadinessResponse | JSONResponse:
        factory = cast(sessionmaker[Session] | None, application.state.session_factory)
        has_env_db = bool(os.environ.get("DATABASE_URL", "").strip())
        if factory is None and not has_env_db:
            if not demo_enabled:
                return JSONResponse(status_code=503, content=ReadinessResponse(
                    status="degraded", mode="pilot", database="not_configured", version=__version__
                ).model_dump())
            return ReadinessResponse(
                status="demo_only",
                mode="demo",
                database="not_configured",
                version=__version__,
            )

        try:
            if factory is None:
                factory = get_or_create_session_factory(request)
            with factory() as db:
                db.execute(text("SELECT 1"))
        except (SQLAlchemyError, RuntimeError, ValueError, OSError):
            degraded = ReadinessResponse(
                status="degraded",
                mode="pilot",
                database="error",
                version=__version__,
            )
            return JSONResponse(status_code=503, content=degraded.model_dump())

        if shared_limiter is not None:
            try:
                shared_limiter.ping()
            except RateLimitBackendUnavailable:
                return JSONResponse(status_code=503, content=ReadinessResponse(
                    status="degraded", mode="pilot", database="ok", redis="error", version=__version__,
                ).model_dump())
        return ReadinessResponse(
            status="ready", mode="pilot", database="ok",
            redis="ok" if shared_limiter is not None else "not_checked", version=__version__,
        )

    def demo_dataset() -> DemoDatasetSummaryResponse:
        try:
            return get_demo_dataset_summary()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def demo_compare(request: DemoCompareRequest) -> DemoCompareResponse:
        try:
            return run_demo_comparison(request)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def demo_reschedule(request: DemoRescheduleRequest) -> DemoRescheduleResponse:
        try:
            return run_demo_reschedule(request)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if demo_enabled:
        application.add_api_route("/api/v1/demo/dataset", demo_dataset, methods=["GET"],
                                  response_model=DemoDatasetSummaryResponse)
        application.add_api_route("/api/v1/demo/compare", demo_compare, methods=["POST"],
                                  response_model=DemoCompareResponse)
        application.add_api_route("/api/v1/demo/reschedule", demo_reschedule, methods=["POST"],
                                  response_model=DemoRescheduleResponse)
    return application


app = create_app()
