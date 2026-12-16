"""API health endpoint tests."""

from fastapi.testclient import TestClient

from carpet_planner.api.main import create_app


def test_health_returns_demo_metadata() -> None:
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
