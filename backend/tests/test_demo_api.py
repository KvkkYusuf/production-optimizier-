"""Tests for the demo dataset summary and EDD vs CP-SAT comparison API endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from carpet_planner.api.main import create_app


def test_demo_dataset_endpoint_returns_summary_and_warnings() -> None:
    client = TestClient(create_app())
    response = client.get("/api/v1/demo/dataset")
    assert response.status_code == 200

    payload = response.json()
    assert payload["is_demo_data"] is True
    assert "Demo verisi" in payload["data_disclaimer"]
    assert payload["site_timezone"] == "Europe/Istanbul"
    assert payload["machine_count"] == 6
    assert payload["order_count"] == 26
    assert len(payload["machines"]) == 6
    assert len([w for w in payload["warnings"] if w["code"] == "UNVERIFIED_DATA"]) == 3


def test_demo_compare_endpoint_returns_baseline_and_cpsat_plans() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/demo/compare",
        json={"max_time_seconds": 6.0, "include_downtime": False},
    )
    assert response.status_code == 200

    payload = response.json()
    assert payload["is_demo_data"] is True
    assert "Demo verisi" in payload["data_disclaimer"]
    assert payload["optimized_status"] in {"OPTIMAL", "FEASIBLE"}
    assert len(payload["constraints_applied"]) >= 5
    assert "oee" in payload["baseline_kpi"]["unavailable_kpis"]
    assert payload["baseline_plan"]["is_draft"] is True
    assert len(payload["baseline_plan"]["operations"]) == 52
    assert payload["optimized_plan"] is not None
    assert payload["optimized_plan"]["is_draft"] is True
    assert len(payload["optimized_plan"]["operations"]) == 52
    assert payload["deltas"]["setup_minutes"]["delta"] <= 0


def test_demo_compare_rejects_out_of_bounds_time_limit() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/demo/compare",
        json={"max_time_seconds": 999.0},
    )
    assert response.status_code == 422


def test_demo_reschedule_endpoint_returns_frozen_and_changed_operations() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/demo/reschedule",
        json={"max_time_seconds": 3.0, "deviation_weight": 10},
    )
    assert response.status_code == 200

    payload = response.json()
    assert payload["is_demo_data"] is True
    assert "Demo verisi" in payload["data_disclaimer"]
    assert payload["status"] in {"OPTIMAL", "FEASIBLE"}
    assert len(payload["downtimes_applied"]) == 1
    assert payload["downtimes_applied"][0]["machine_code"] == "L03"
    assert payload["summary"]["completed_count"] > 0
    assert payload["rescheduled_plan"] is not None
    assert payload["rescheduled_plan"]["is_draft"] is True
    assert len(payload["rescheduled_plan"]["operations"]) == 52
    assert len(payload["changes"]) == 52
