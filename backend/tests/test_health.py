"""API health endpoint tests."""

import pytest
from fastapi.testclient import TestClient

from carpet_planner.api.main import create_app


def test_health_returns_demo_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("APP_ENV", "development")
    client = TestClient(create_app())
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["mode"] == "demo"
    assert payload["version"] == "0.1.0"
    assert "Demo verisi" in payload["data_disclaimer"]


def test_unknown_route_returns_404() -> None:
    client = TestClient(create_app())
    response = client.get("/does-not-exist")
    assert response.status_code == 404


def test_production_disables_anonymous_demo_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SESSION_CSRF_SECRET", "synthetic-test-secret-at-least-32-bytes")
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://pilot.example.invalid")
    monkeypatch.setenv("COOKIE_SECURE", "true")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    client = TestClient(create_app())
    assert client.get("/health").json()["demo_enabled"] is False
    assert client.get("/health/ready").status_code == 503
    assert client.get("/api/v1/demo/dataset").status_code == 404
    assert client.post("/api/v1/demo/compare", json={}).status_code == 404
    assert client.post("/api/v1/demo/reschedule", json={}).status_code == 404
    assert client.get("/api/v1/demo/dataset").headers["cache-control"] == "no-store"
