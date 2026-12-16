"""FastAPI application factory and health endpoint for demo/foundation stage."""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from carpet_planner import __version__


class HealthResponse(BaseModel):
    """Health check response schema."""

    status: Literal["ok"]
    mode: Literal["demo"]
    version: str
    data_disclaimer: str


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    application = FastAPI(title="Carpet Production Optimizer", version=__version__)

    @application.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            mode="demo",
            version=__version__,
            data_disclaimer="Demo verisi - gercek fabrika verisi degildir",
        )

    return application


app = create_app()
