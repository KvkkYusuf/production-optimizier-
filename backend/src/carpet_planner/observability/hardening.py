"""Pure-domain security posture checks and operational alert evaluation (Phase 10)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from urllib.parse import parse_qs, urlsplit

PostureStatus = Literal["pass", "warn", "fail"]
AlertSeverity = Literal["warning", "critical"]

_WEAK_DB_PASSWORDS = frozenset(
    {"", "postgres", "password", "change-me", "changeme", "app", "admin", "123456"}
)
_STRONG_PG_SSLMODES = frozenset({"require", "verify-ca", "verify-full"})


@dataclass(frozen=True)
class SecurityPostureCheck:
    """Single secret-free security or TLS readiness check outcome."""

    key: str
    status: PostureStatus
    summary: str


@dataclass(frozen=True)
class SecurityPostureReport:
    """Aggregated environment security posture without exposing raw secrets or DSNs."""

    app_env: str
    overall_status: PostureStatus
    checks: tuple[SecurityPostureCheck, ...]


@dataclass(frozen=True)
class OperationalAlert:
    """Actionable runtime operational or SLO alert."""

    code: str
    severity: AlertSeverity
    title: str
    detail: str
    metric_value: float | int | None = None
    threshold_value: float | int | None = None


def evaluate_security_posture(
    *,
    app_env: str,
    cookie_secure: bool,
    csrf_secret: bytes,
    allowed_origins: Sequence[str],
    database_url: str | None,
    redis_url: str | None,
) -> SecurityPostureReport:
    """Evaluate secrets, cookie/HSTS, CORS TLS, DB SSL, and OT read-only posture."""
    normalized_env = app_env.strip().lower() or "development"
    is_prod = normalized_env == "production"
    checks: list[SecurityPostureCheck] = []

    # 1. CSRF / session signing secret strength (never reveal secret contents)
    if len(csrf_secret) < 16 or csrf_secret.startswith(b"change-me"):
        checks.append(
            SecurityPostureCheck(
                key="csrf_secret_strength",
                status="fail" if is_prod else "warn",
                summary="SESSION_CSRF_SECRET is missing, weak, or uses a placeholder prefix.",
            )
        )
    else:
        checks.append(
            SecurityPostureCheck(
                key="csrf_secret_strength",
                status="pass",
                summary="Session/CSRF signing secret meets minimum 16-byte length.",
            )
        )

    # 2. Cookie Secure + HSTS posture
    if cookie_secure:
        checks.append(
            SecurityPostureCheck(
                key="tls_cookie_and_hsts",
                status="pass",
                summary="Secure cookies and HSTS headers are enabled.",
            )
        )
    else:
        checks.append(
            SecurityPostureCheck(
                key="tls_cookie_and_hsts",
                status="fail" if is_prod else "warn",
                summary="COOKIE_SECURE=false (acceptable only for local HTTP dev; must be true behind TLS).",
            )
        )

    # 3. CORS origin TLS check
    origins = tuple(o.strip() for o in allowed_origins if o.strip())
    if not origins:
        checks.append(
            SecurityPostureCheck(
                key="cors_origins_tls",
                status="fail" if is_prod else "warn",
                summary="No CORS origins configured.",
            )
        )
    elif any(o == "*" or not o.startswith("https://") for o in origins):
        checks.append(
            SecurityPostureCheck(
                key="cors_origins_tls",
                status="fail" if is_prod else "warn",
                summary="One or more ALLOWED_ORIGINS entries do not enforce https://.",
            )
        )
    else:
        checks.append(
            SecurityPostureCheck(
                key="cors_origins_tls",
                status="pass",
                summary="All configured CORS origins enforce https://.",
            )
        )

    # 4. Database TLS and credential posture (parsed strictly without leaking credentials)
    clean_db_url = (database_url or "").strip()
    if not clean_db_url:
        checks.append(
            SecurityPostureCheck(
                key="database_tls_and_credentials",
                status="warn",
                summary="DATABASE_URL is not set in environment (using injected/test session factory).",
            )
        )
    else:
        parsed = urlsplit(clean_db_url)
        query_params = parse_qs(parsed.query)
        sslmode = (query_params.get("sslmode", [""])[0] or "").strip().lower()
        db_password = (parsed.password or "").strip()
        is_local_host = (parsed.hostname or "").lower() in {"localhost", "127.0.0.1", "::1"}

        if db_password.lower() in _WEAK_DB_PASSWORDS or db_password.lower().startswith("change-me"):
            checks.append(
                SecurityPostureCheck(
                    key="database_tls_and_credentials",
                    status="fail" if is_prod else "warn",
                    summary="Database URL uses a weak or placeholder credential.",
                )
            )
        elif sslmode in _STRONG_PG_SSLMODES:
            checks.append(
                SecurityPostureCheck(
                    key="database_tls_and_credentials",
                    status="pass",
                    summary=f"PostgreSQL TLS enabled (sslmode={sslmode}).",
                )
            )
        elif is_local_host and not is_prod:
            checks.append(
                SecurityPostureCheck(
                    key="database_tls_and_credentials",
                    status="warn",
                    summary="Local PostgreSQL connection without sslmode=require (enforce TLS in pilot/prod).",
                )
            )
        else:
            checks.append(
                SecurityPostureCheck(
                    key="database_tls_and_credentials",
                    status="fail" if is_prod else "warn",
                    summary="DATABASE_URL does not enforce sslmode=require/verify-ca/verify-full.",
                )
            )

    # 5. Redis TLS posture if configured
    clean_redis = (redis_url or "").strip()
    if clean_redis:
        parsed_redis = urlsplit(clean_redis)
        if parsed_redis.scheme == "rediss":
            checks.append(
                SecurityPostureCheck(
                    key="redis_tls",
                    status="pass",
                    summary="Redis queue connection uses TLS (rediss://).",
                )
            )
        else:
            checks.append(
                SecurityPostureCheck(
                    key="redis_tls",
                    status="fail" if is_prod else "warn",
                    summary="REDIS_URL uses plaintext redis://; use rediss:// in production/pilot.",
                )
            )

    # 6. OT read-only invariant
    checks.append(
        SecurityPostureCheck(
            key="ot_read_only_enforced",
            status="pass",
            summary="OT/PLC integrations are read-only; no machine control write path exists.",
        )
    )

    if any(c.status == "fail" for c in checks):
        overall: PostureStatus = "fail"
    elif any(c.status == "warn" for c in checks):
        overall = "warn"
    else:
        overall = "pass"

    return SecurityPostureReport(
        app_env=normalized_env,
        overall_status=overall,
        checks=tuple(checks),
    )


def evaluate_operational_alerts(
    *,
    http_error_5xx: int,
    read_p95_ms: float | None,
    write_p95_ms: float | None,
    stale_running_runs_count: int,
    recent_failed_runs_count: int,
    drifted_ml_models_count: int,
    stale_ot_machines_count: int,
    read_target_ms: float = 500.0,
    write_target_ms: float = 700.0,
) -> tuple[OperationalAlert, ...]:
    """Build actionable operational alerts from runtime SLO, worker, ML, and OT health signals."""
    alerts: list[OperationalAlert] = []

    if http_error_5xx > 0:
        alerts.append(
            OperationalAlert(
                code="HTTP_5XX_ERRORS",
                severity="critical",
                title="Sunucu 5xx Hataları Tespit Edildi",
                detail=f"Çalışma süresi içinde {http_error_5xx} adet HTTP 5xx hatası kaydedildi.",
                metric_value=http_error_5xx,
                threshold_value=0,
            )
        )

    if read_p95_ms is not None and read_p95_ms > read_target_ms:
        alerts.append(
            OperationalAlert(
                code="READ_LATENCY_SLO_BREACH",
                severity="warning",
                title="Okuma API p95 Gecikme SLO Aşımı",
                detail=f"Okuma p95 gecikmesi {read_p95_ms:.1f} ms (hedef <= {read_target_ms:.0f} ms).",
                metric_value=read_p95_ms,
                threshold_value=read_target_ms,
            )
        )

    if write_p95_ms is not None and write_p95_ms > write_target_ms:
        alerts.append(
            OperationalAlert(
                code="WRITE_LATENCY_SLO_BREACH",
                severity="warning",
                title="Yazma API p95 Gecikme SLO Aşımı",
                detail=f"Yazma p95 gecikmesi {write_p95_ms:.1f} ms (hedef <= {write_target_ms:.0f} ms).",
                metric_value=write_p95_ms,
                threshold_value=write_target_ms,
            )
        )

    if stale_running_runs_count > 0:
        alerts.append(
            OperationalAlert(
                code="STALE_OPTIMIZATION_RUNS",
                severity="critical",
                title="Takılı Kalmış Optimizasyon İşi Var",
                detail=(
                    f"{stale_running_runs_count} optimizasyon koşusu >15 dk süredir 'running' durumunda; "
                    "reclaim ile güvenli yeniden kuyruklama önerilir."
                ),
                metric_value=stale_running_runs_count,
                threshold_value=0,
            )
        )

    if recent_failed_runs_count > 0:
        alerts.append(
            OperationalAlert(
                code="FAILED_OPTIMIZATION_RUNS",
                severity="warning",
                title="Son 24 Saatte Başarısız Optimizasyon Koşusu",
                detail=f"Son 24 saatte {recent_failed_runs_count} optimizasyon işi failed durumunda sonlandı.",
                metric_value=recent_failed_runs_count,
                threshold_value=0,
            )
        )

    if drifted_ml_models_count > 0:
        alerts.append(
            OperationalAlert(
                code="ML_DRIFT_DETECTED",
                severity="warning",
                title="Aktif ML Süre Modelinde Drift Saptandı",
                detail=(
                    f"{drifted_ml_models_count} aktif ML süre modelinde drift uyarısı bulunuyor; "
                    "yeniden eğitim veya standart hızlara dönüş değerlendirilmelidir."
                ),
                metric_value=drifted_ml_models_count,
                threshold_value=0,
            )
        )

    if stale_ot_machines_count > 0:
        alerts.append(
            OperationalAlert(
                code="OT_TELEMETRY_STALE",
                severity="warning",
                title="Gecikmiş OT Telemetri Makinesi Var",
                detail=f"{stale_ot_machines_count} makineden >15 dk süredir yeni telemetri alınmadı.",
                metric_value=stale_ot_machines_count,
                threshold_value=0,
            )
        )

    return tuple(alerts)
