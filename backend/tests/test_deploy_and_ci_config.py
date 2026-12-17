"""Static verification tests for production containers, TLS reverse proxy, and CI gates."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_ci_workflow_covers_required_quality_gates() -> None:
    ci_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    assert ci_path.is_file()
    text = ci_path.read_text(encoding="utf-8")

    for required in (
        "ruff check backend scripts",
        "mypy --config-file backend/pyproject.toml backend/src",
        "alembic -c backend/alembic.ini upgrade head",
        "alembic -c backend/alembic.ini downgrade base",
        "pytest backend/tests -q",
        "python scripts/rehearse_demo.py",
        "npm run typecheck",
        "npm run test",
        "npm run build",
        "docker build -f backend/Dockerfile",
        "docker build -f frontend/Dockerfile",
    ):
        assert required in text, f"Missing CI check: {required}"


def test_dockerfiles_and_dockerignore_hardening() -> None:
    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
    for ignored in (".env", "data/real", ".venv", "frontend/node_modules"):
        assert ignored in dockerignore, f"Missing .dockerignore entry: {ignored}"

    backend_df = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "USER appuser" in backend_df
    assert "HEALTHCHECK" in backend_df
    assert "data/real" not in backend_df

    frontend_df = (REPO_ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    assert "AS builder" in frontend_df
    assert "deploy/nginx.conf" in frontend_df
    assert "HEALTHCHECK" in frontend_df


def test_nginx_tls_and_security_headers() -> None:
    nginx_conf = (REPO_ROOT / "deploy" / "nginx.conf").read_text(encoding="utf-8")
    for directive in (
        "server_tokens off;",
        "ssl_protocols TLSv1.2 TLSv1.3;",
        "Strict-Transport-Security",
        "X-Frame-Options",
        "X-Content-Type-Options",
        "Content-Security-Policy",
        "client_max_body_size",
        "location /api/",
        "location /health",
        "proxy_pass http://api:8000;",
        "return 301 https://$host$request_uri;",
    ):
        assert directive in nginx_conf, f"Missing nginx directive: {directive}"


def test_production_compose_enforces_isolation_and_required_secrets() -> None:
    compose_text = (REPO_ROOT / "deploy" / "docker-compose.prod.yml").read_text(encoding="utf-8")
    for required in (
        "APP_ENV: production",
        'COOKIE_SECURE: "true"',
        "no-new-privileges:true",
        "--maxmemory-policy",
        "noeviction",
        "${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD}",
        "${DATABASE_URL:?set DATABASE_URL}",
        "${SESSION_CSRF_SECRET:?set SESSION_CSRF_SECRET}",
        "${ALLOWED_ORIGINS:?set ALLOWED_ORIGINS}",
    ):
        assert required in compose_text, f"Missing compose setting: {required}"

    # Verify only the proxy service declares host port bindings.
    port_blocks = re.findall(r"(?m)^\s{2}(\w+):[\s\S]*?(?=^\s{2}\w+:|\Z)", compose_text)
    assert port_blocks
    lines = compose_text.splitlines()
    current_service: str | None = None
    services_with_ports: list[str] = []
    in_services = False
    for line in lines:
        if line == "services:":
            in_services = True
            continue
        if in_services and line and not line.startswith(" "):
            break
        if in_services:
            svc_match = re.match(r"^  ([a-z0-9_]+):\s*$", line)
            if svc_match:
                current_service = svc_match.group(1)
            elif current_service and re.match(r"^    ports:\s*$", line):
                services_with_ports.append(current_service)

    assert services_with_ports == ["proxy"]
