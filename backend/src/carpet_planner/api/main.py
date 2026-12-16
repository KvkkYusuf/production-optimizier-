"""FastAPI application factory, health endpoint, and demo comparison endpoints."""

from __future__ import annotations

from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from carpet_planner import __version__
from carpet_planner.api.demo_service import (
    get_demo_dataset_summary,
    run_demo_comparison,
    run_demo_reschedule,
)
from carpet_planner.api.schemas import (
    DemoCompareRequest,
    DemoCompareResponse,
    DemoDatasetSummaryResponse,
    DemoRescheduleRequest,
    DemoRescheduleResponse,
)


class HealthResponse(BaseModel):
    """Health check response schema."""

    status: Literal["ok"]
    mode: Literal["demo"]
    version: str
    data_disclaimer: str


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    application = FastAPI(title="Carpet Production Optimizer", version=__version__)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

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
