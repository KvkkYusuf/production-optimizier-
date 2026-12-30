"""Unit tests for Phase 10 technical hardening: DB pool, observability, readiness, worker, CLIs."""

from __future__ import annotations

import importlib.util
import json
import logging
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from carpet_planner.api.main import create_app
from carpet_planner.auth.service import AuthSettings
from carpet_planner.db.base import DbPoolConfig, create_db_engine
from carpet_planner.integrations import load_demo_dataset
from carpet_planner.observability.hardening import (
    evaluate_operational_alerts,
    evaluate_security_posture,
)
from carpet_planner.observability.metrics import (
    RuntimeMetricsCollector,
    compute_percentile,
    format_structured_request_log,
    sanitize_request_id,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_script_module(name: str, relative_path: str) -> object:
    path = REPO_ROOT / relative_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_db_pool_config_defaults_env_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "DB_POOL_SIZE",
        "DB_MAX_OVERFLOW",
        "DB_POOL_TIMEOUT_SECONDS",
        "DB_POOL_RECYCLE_SECONDS",
        "DB_STATEMENT_TIMEOUT_MS",
        "DB_IDLE_TX_TIMEOUT_MS",
    ):
        monkeypatch.delenv(var, raising=False)

    default_cfg = DbPoolConfig.from_env()
    assert default_cfg.pool_size == 5
    assert default_cfg.max_overflow == 10
    assert default_cfg.pool_timeout_seconds == 15
    assert default_cfg.statement_timeout_ms == 15000
    assert default_cfg.idle_in_transaction_timeout_ms == 30000

    monkeypatch.setenv("DB_POOL_SIZE", "12")
    monkeypatch.setenv("DB_STATEMENT_TIMEOUT_MS", "9000")
    custom_cfg = DbPoolConfig.from_env()
    assert custom_cfg.pool_size == 12
    assert custom_cfg.statement_timeout_ms == 9000

    monkeypatch.setenv("DB_POOL_SIZE", "999")
    with pytest.raises(ValueError, match="DB_POOL_SIZE"):
        DbPoolConfig.from_env()

    monkeypatch.setenv("DB_POOL_SIZE", "not-an-int")
    with pytest.raises(ValueError, match="DB_POOL_SIZE"):
        DbPoolConfig.from_env()


def test_create_db_engine_configures_postgresql_timeouts_lazily() -> None:
    cfg = DbPoolConfig(
        pool_size=7,
        max_overflow=3,
        pool_timeout_seconds=10,
        pool_recycle_seconds=900,
        statement_timeout_ms=8000,
        idle_in_transaction_timeout_ms=12000,
    )
    engine = create_db_engine("postgresql+psycopg://localhost/carpet_unit", pool_config=cfg)
    try:
        assert engine.pool.size() == 7  # type: ignore[attr-defined]
        assert engine.url.database == "carpet_unit"
    finally:
        engine.dispose()


def test_sanitize_request_id_and_percentiles() -> None:
    assert sanitize_request_id("req-abc_123.4") == "req-abc_123.4"
    generated = sanitize_request_id("bad header\r\nInject: evil")
    assert len(generated) == 32
    assert generated.isalnum()
    assert sanitize_request_id("x" * 65) != "x" * 65

    assert compute_percentile([], 50.0) is None
    assert compute_percentile([10.0], 95.0) == 10.0
    assert compute_percentile([10.0, 20.0, 30.0, 40.0], 50.0) == 25.0
    assert compute_percentile([10.0, 20.0, 30.0, 40.0], 95.0) == 38.5


def test_runtime_metrics_collector_bounds_and_structured_logs() -> None:
    collector = RuntimeMetricsCollector(max_samples=3)
    for ms in (10.0, 20.0, 30.0, 40.0):
        collector.record("GET", "/health", 200, ms)
    collector.record("POST", "/api/v1/demo/compare", 422, 120.0)
    collector.record("POST", "/api/v1/demo/compare", 500, 250.0)
    for i in range(135):
        collector.record("GET", f"/r/{i}", 200, 1.0)

    snap = collector.snapshot()
    assert snap.total_requests == 141
    assert snap.error_4xx == 1
    assert snap.error_5xx == 1
    assert len(snap.recent_errors) == 1
    assert snap.recent_errors[0].status_code == 500
    assert snap.recent_errors[0].route_template == "/api/v1/demo/compare"
    assert snap.read_latency.sample_count == 3  # FIFO bounded at max_samples=3
    assert snap.write_latency.sample_count == 2
    assert snap.write_latency.max_ms == 250.0
    assert "__other__" in snap.per_route_counts

    # Recent errors ring buffer stays bounded at 50 entries.
    for idx in range(60):
        collector.record("GET", f"/err/{idx}", 502, 1.0, request_id=f"req-{idx}")
    bounded_snap = collector.snapshot()
    assert len(bounded_snap.recent_errors) == 50
    assert bounded_snap.recent_errors[-1].request_id == "req-59"

    log_line = format_structured_request_log(
        request_id="trace-1",
        method="get",
        path="/api/v1/demo/dataset",
        status_code=200,
        duration_ms=4.3219,
    )
    parsed = json.loads(log_line)
    assert parsed["event"] == "http_request"
    assert parsed["request_id"] == "trace-1"
    assert parsed["method"] == "GET"
    assert parsed["path"] == "/api/v1/demo/dataset"
    assert parsed["duration_ms"] == 4.322
    assert "cookie" not in log_line.lower()
    assert "token" not in log_line.lower()


def test_middleware_readiness_and_unauthenticated_ops_metrics(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    app = create_app()
    client = TestClient(app)

    logging.getLogger("carpet_planner.http").disabled = False
    with caplog.at_level(logging.INFO, logger="carpet_planner.http"):
        ready_resp = client.get("/health/ready", headers={"X-Request-ID": "pilot-req-99"})
    assert ready_resp.status_code == 200
    assert ready_resp.headers["X-Request-ID"] == "pilot-req-99"
    assert float(ready_resp.headers["Server-Timing"].removeprefix("app;dur=")) >= 0
    assert ready_resp.json()["status"] == "demo_only"
    assert ready_resp.json()["database"] == "not_configured"
    assert any("pilot-req-99" in rec.message for rec in caplog.records)

    # Without DB configured, /api/v1/ops/metrics fails closed at 503.
    unconfigured_ops = client.get("/api/v1/ops/metrics")
    assert unconfigured_ops.status_code == 503

    # With DB configured but no session cookie, /api/v1/ops/metrics enforces 401.
    pilot_app = create_app(session_factory=sessionmaker())
    pilot_client = TestClient(pilot_app)
    unauth_ops = pilot_client.get("/api/v1/ops/metrics")
    assert unauth_ops.status_code == 401


def test_health_ready_returns_503_when_db_probe_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://127.0.0.1:1/unreachable_db")
    bad_engine = create_engine("postgresql+psycopg://127.0.0.1:1/unreachable_db")
    bad_factory = sessionmaker(bind=bad_engine)
    app = create_app(session_factory=bad_factory)
    try:
        client = TestClient(app)
        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["mode"] == "pilot"

        ready_resp = client.get("/health/ready")
        assert ready_resp.status_code == 503
        body = ready_resp.json()
        assert body["status"] == "degraded"
        assert body["database"] == "error"
        assert "unreachable_db" not in ready_resp.text
    finally:
        bad_engine.dispose()


def test_dramatiq_app_exports_broker_and_actor() -> None:
    from carpet_planner.worker import dramatiq_app

    assert dramatiq_app.broker is not None
    assert dramatiq_app.run_optimization_actor.actor_name == "run_optimization_actor"


def test_bootstrap_password_validator() -> None:
    bootstrap = _load_script_module("bootstrap_pilot_site", "scripts/bootstrap_pilot_site.py")
    bootstrap.validate_bootstrap_password("StrongPilot!2026")  # type: ignore[attr-defined]
    for weak in ("short1A", "alllowercase1234", "ALLUPPERCASE1234", "NoDigitsHereAAAA"):
        with pytest.raises(ValueError):
            bootstrap.validate_bootstrap_password(weak)  # type: ignore[attr-defined]


def test_benchmark_helpers_scale_and_evaluate_slos() -> None:
    bench = _load_script_module("benchmark_pilot_slo", "scripts/benchmark_pilot_slo.py")
    loaded = load_demo_dataset(REPO_ROOT / "data" / "demo")
    assert loaded.is_valid and loaded.dataset is not None

    scaled = bench.build_scaled_synthetic_dataset(loaded.dataset, target_orders=10)  # type: ignore[attr-defined]
    assert len(scaled.orders) == 10
    assert scaled.orders[0].order_no == "SYN-0001"
    assert scaled.orders[-1].order_no == "SYN-0010"
    assert scaled.is_demo_data is True

    lat = bench.summarize_latencies([5.0, 15.0, 25.0, 35.0])  # type: ignore[attr-defined]
    assert lat["count"] == 4
    assert lat["p50_ms"] == 20.0

    slo_pass = bench.evaluate_slo_targets(  # type: ignore[attr-defined]
        read_p95_ms=42.0,
        write_p95_ms=210.0,
        solver_runtime_s=2.5,
        solver_limit_s=5.0,
    )
    assert slo_pass["all_passed"] is True

    slo_fail = bench.evaluate_slo_targets(  # type: ignore[attr-defined]
        read_p95_ms=650.0,
        write_p95_ms=210.0,
        solver_runtime_s=2.5,
        solver_limit_s=5.0,
    )
    assert slo_fail["all_passed"] is False
    assert slo_fail["read_p95_under_500ms"] is False

    slo_unmeasured = bench.evaluate_slo_targets(
        read_p95_ms=42.0, write_p95_ms=None, solver_runtime_s=2.5, solver_limit_s=5.0,
    )
    assert slo_unmeasured["write_p95_under_700ms"] is None
    assert slo_unmeasured["all_passed"] is None


def test_auth_settings_production_enforces_https_allowed_origins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SESSION_CSRF_SECRET", "prod-csrf-secret-at-least-32-chars")
    monkeypatch.setenv("COOKIE_SECURE", "true")
    monkeypatch.setenv("ALLOWED_ORIGINS", "http://insecure.example")

    with pytest.raises(RuntimeError, match="https://"):
        AuthSettings.from_env()

    monkeypatch.setenv("ALLOWED_ORIGINS", "https://pilot.factory.example")
    cfg = AuthSettings.from_env()
    assert cfg.allowed_origins == ("https://pilot.factory.example",)


def test_security_posture_and_operational_alerts_without_leaking_secrets() -> None:
    secret_pw = "SuperSecretDbPassword!99"
    weak_report = evaluate_security_posture(
        app_env="production",
        cookie_secure=False,
        csrf_secret=b"change-me",
        allowed_origins=("http://localhost:5173",),
        database_url=f"postgresql+psycopg://app:{secret_pw}@db.internal:5432/carpet",
        redis_url="redis://cache.internal:6379/0",
    )
    assert weak_report.overall_status == "fail"
    serialized = " ".join(c.summary for c in weak_report.checks)
    assert secret_pw not in serialized
    assert "change-me" not in serialized

    strong_report = evaluate_security_posture(
        app_env="production",
        cookie_secure=True,
        csrf_secret=b"strong-32-byte-production-secret!!",
        allowed_origins=("https://planner.example",),
        database_url=f"postgresql+psycopg://app:{secret_pw}@db.internal:5432/carpet?sslmode=verify-full",
        redis_url="rediss://cache.internal:6379/0",
    )
    assert strong_report.overall_status == "pass"

    alerts = evaluate_operational_alerts(
        http_error_5xx=2,
        read_p95_ms=610.0,
        write_p95_ms=800.0,
        stale_running_runs_count=1,
        recent_failed_runs_count=3,
        drifted_ml_models_count=1,
        stale_ot_machines_count=2,
    )
    codes = {a.code for a in alerts}
    assert codes == {
        "HTTP_5XX_ERRORS",
        "READ_LATENCY_SLO_BREACH",
        "WRITE_LATENCY_SLO_BREACH",
        "STALE_OPTIMIZATION_RUNS",
        "FAILED_OPTIMIZATION_RUNS",
        "ML_DRIFT_DETECTED",
        "OT_TELEMETRY_STALE",
    }


def test_production_connection_security_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    from carpet_planner.worker.queue import DramatiqOptimizationQueue
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(RuntimeError, match="verify-full"):
        create_db_engine("postgresql+psycopg://db.invalid/test")
    with pytest.raises(RuntimeError, match="authenticated rediss"):
        DramatiqOptimizationQueue(redis_url="redis://cache.invalid/0")
    with pytest.raises(RuntimeError, match="certificate verification"):
        DramatiqOptimizationQueue(redis_url="rediss://:synthetic@cache.invalid/0?ssl_cert_reqs=none")

def test_request_logging_omits_unmatched_path_and_query(caplog: pytest.LogCaptureFixture) -> None:
    app = create_app()
    with TestClient(app) as client, caplog.at_level(logging.INFO, logger="carpet_planner.http"):
        response = client.get("/api/synthetic-private-path?value=synthetic-private-query")
    assert response.status_code == 404
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    lines = [rec.message for rec in caplog.records if rec.name == "carpet_planner.http"]
    assert lines
    assert all("synthetic-private" not in line for line in lines)
    assert json.loads(lines[-1])["path"] == "__unmatched__"


def test_image_vulnerability_gate_fails_closed() -> None:
    gate = _load_script_module("check_image_scan", "scripts/check_image_scan.py")
    report = {"Results": [{"Vulnerabilities": [
        {"Severity": "CRITICAL", "VulnerabilityID": "CVE-test-1", "PkgName": "one"},
        {"Severity": "HIGH", "VulnerabilityID": "CVE-test-2", "PkgName": "two", "FixedVersion": "1.1"},
        {"Severity": "HIGH", "VulnerabilityID": "CVE-test-3", "PkgName": "three"},
    ]}]}
    assert gate.evaluate(report) == (2, 1)  # type: ignore[attr-defined]
    assert gate.evaluate({"Results": [{"Vulnerabilities": []}]}) == (0, 0)  # type: ignore[attr-defined]
    with pytest.raises(ValueError):
        gate.evaluate({"Results": []})  # type: ignore[attr-defined]
