FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN groupadd --gid 10001 appuser && \
    useradd --uid 10001 --gid 10001 --shell /usr/sbin/nologin --create-home appuser

WORKDIR /app

COPY backend/pyproject.toml ./backend/pyproject.toml
COPY backend/constraints-py312.txt ./backend/constraints-py312.txt
COPY backend/src ./backend/src
COPY backend/alembic ./backend/alembic
COPY backend/alembic.ini ./backend/alembic.ini
COPY data/demo ./data/demo
COPY scripts/bootstrap_pilot_site.py ./scripts/bootstrap_pilot_site.py
COPY scripts/provision_db_roles.py ./scripts/provision_db_roles.py

RUN pip install --upgrade pip setuptools==84.2.1 && \
    pip install -c backend/constraints-py312.txt ./backend && \
    python -m pip check && \
    python -m pip uninstall -y pip && \
    python -c "import importlib.util; assert importlib.util.find_spec('pip') is None" && \
    chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=3)"]

CMD ["uvicorn", "carpet_planner.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"]
