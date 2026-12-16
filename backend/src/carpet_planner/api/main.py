"""FastAPI application factory, health endpoint, auth/tenancy, and demo endpoints."""

from __future__ import annotations

from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.base import RequestResponseEndpoint

from carpet_planner import __version__
from carpet_planner.api.auth_routes import router as auth_router
from carpet_planner.api.demo_service import (
    get_demo_dataset_summary,
    run_demo_comparison,
    run_demo_reschedule,
)
from carpet_planner.api.import_routes import router as import_router
from carpet_planner.api.optimization_routes import router as optimization_router
from carpet_planner.api.plan_routes import router as plan_router
from carpet_planner.api.resource_routes import router as resource_router
from carpet_planner.api.schemas import (
    DemoCompareRequest,
    DemoCompareResponse,
    DemoDatasetSummaryResponse,
    DemoRescheduleRequest,
    DemoRescheduleResponse,
)
from carpet_planner.auth.rate_limiter import LoginRateLimiter, ScopedRateLimiter
from carpet_planner.auth.service import AuthSettings
from carpet_planner.worker.queue import OptimizationJobQueue

_NO_STORE_PREFIXES = ("/api/v1/auth/", "/api/v1/me", "/api/v1/audit-logs")


class HealthResponse(BaseModel):
    """Health check response schema."""

    status: Literal["ok"]
    mode: Literal["demo"]
    version: str
    data_disclaimer: str


def create_app(
    *,
    session_factory: sessionmaker[Session] | None = None,
    auth_settings: AuthSettings | None = None,
    rate_limiter: LoginRateLimiter | None = None,
    import_rate_limiter: ScopedRateLimiter | None = None,
    optimization_queue: OptimizationJobQueue | None = None,
    optimization_rate_limiter: ScopedRateLimiter | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = auth_settings if auth_settings is not None else AuthSettings.from_env()
    resolved_limiter = rate_limiter if rate_limiter is not None else LoginRateLimiter()
    resolved_import_limiter = (
        import_rate_limiter if import_rate_limiter is not None else ScopedRateLimiter()
    )
    resolved_opt_limiter = (
        optimization_rate_limiter
        if optimization_rate_limiter is not None
        else ScopedRateLimiter(max_requests=20, window_seconds=300)
    )

    application = FastAPI(title="Carpet Production Optimizer", version=__version__)
    application.state.session_factory = session_factory
    application.state.auth_settings = resolved_settings
    application.state.rate_limiter = resolved_limiter
    application.state.import_rate_limiter = resolved_import_limiter
    application.state.optimization_queue = optimization_queue
    application.state.optimization_rate_limiter = resolved_opt_limiter

    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_settings.allowed_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )

    @application.middleware("http")
    async def attach_security_headers(
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        if resolved_settings.cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path.startswith(_NO_STORE_PREFIXES):
            response.headers["Cache-Control"] = "no-store"
        return response

    application.include_router(auth_router)
    application.include_router(import_router)
    application.include_router(optimization_router)
    application.include_router(plan_router)
    application.include_router(resource_router)

    @application.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            mode="demo",
            version=__version__,
            data_disclaimer="Demo verisi - gercek fabrika verisi degildir",
        )

    @application.get("/api/v1/demo/dataset", response_model=DemoDatasetSummaryResponse)
    def demo_dataset() -> DemoDatasetSummaryResponse:
        try:
            return get_demo_dataset_summary()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/api/v1/demo/compare", response_model=DemoCompareResponse)
    def demo_compare(request: DemoCompareRequest) -> DemoCompareResponse:
        try:
            return run_demo_comparison(request)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/api/v1/demo/reschedule", response_model=DemoRescheduleResponse)
    def demo_reschedule(request: DemoRescheduleRequest) -> DemoRescheduleResponse:
        try:
            return run_demo_reschedule(request)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return application


app = create_app()
