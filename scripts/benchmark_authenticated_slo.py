"""Real loopback HTTP, PostgreSQL/Redis, synthetic-only 10k/100k acceptance profiles.

Requires a newly migrated EMPTY loopback DB named carpet_benchmark*, explicit
--synthetic, TEST_DATABASE_URL and TEST_REDIS_URL. No production connections.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import platform
import secrets
import socket
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from typing import Any
from urllib.parse import urlsplit

import httpx
from bootstrap_pilot_site import BootstrapUserSpec, bootstrap_pilot_entities
from carpet_planner.auth.passwords import hash_password
from carpet_planner.auth.rbac import Role
from carpet_planner.db.base import create_db_engine, create_session_factory
from carpet_planner.db.models import Company, OrderRow, Site, User, UserSite
from carpet_planner.integrations.synthetic_pilot_seeder import seed_synthetic_pilot_site
from carpet_planner.observability.metrics import compute_percentile
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]


def _summary(samples: list[float], errors: int, elapsed: float) -> dict[str, Any]:
    return {
        "count": len(samples), "errors": errors,
        "p50_ms": compute_percentile(sorted(samples), 50.0),
        "p95_ms": compute_percentile(sorted(samples), 95.0),
        "p99_ms": compute_percentile(sorted(samples), 99.0),
        "throughput_rps": round(len(samples) / max(elapsed, 0.0001), 2),
    }


def _seed(db: Session, rows: int, sites_count: int, users: int) -> tuple[list[uuid.UUID], list[tuple[str, uuid.UUID]], str, uuid.UUID]:
    label = f"SLO-{rows}-{uuid.uuid4().hex[:8]}"
    pw = f"LabAa1!{secrets.token_hex(20)}"
    primary_email = f"account-{label.lower()}@synthetic.invalid"
    boot = bootstrap_pilot_entities(
        db, company_name=label, site_name=f"{label}-site-0", timezone="Europe/Istanbul",
        users=[BootstrapUserSpec(email=primary_email, full_name="Synthetic planner", role=Role.PLANNER)],
        initial_password=pw,
    )
    seed_synthetic_pilot_site(
        db, company_id=boot.company_id, site_id=boot.site_id,
        data_dir=ROOT / "data/synthetic_pilot", dry_run=False,
    )
    site_ids = [boot.site_id]
    for i in range(1, sites_count):
        site = Site(company_id=boot.company_id, name=f"{label}-site-{i}", timezone="Europe/Istanbul")
        db.add(site)
        db.flush()
        site_ids.append(site.id)
    for i, site_id in enumerate(site_ids):
        existing = int(db.scalar(select(func.count()).select_from(OrderRow).where(OrderRow.site_id == site_id)) or 0)
        target = rows // sites_count - existing
        db.execute(text("""
            INSERT INTO orders(company_id,site_id,order_no,customer_name,order_date,requested_due_at,priority,status)
            SELECT :company_id,:site_id,:prefix || n::text,'Synthetic historical customer',
                DATE '2025-01-01', TIMESTAMPTZ '2025-01-01 00:00:00+00' + n * interval '1 minute',
                3,'completed'
            FROM generate_series(1,:target) n
        """), {"company_id":boot.company_id,"site_id":site_id,"prefix":f"HIST-{i}-","target":target})
    shared_hash = hash_password(pw)
    accounts = [(primary_email, site_ids[0])]
    for i in range(1, users):
        email = f"account-{i}-{label.lower()}@synthetic.invalid"
        user = User(company_id=boot.company_id, email=email, full_name=f"Synthetic user {i}",
                    role="planner", password_hash=shared_hash)
        db.add(user)
        db.flush()
        site_id = site_ids[i % sites_count]
        db.add(UserSite(company_id=boot.company_id, user_id=user.id, site_id=site_id))
        accounts.append((email, site_id))
    db.commit()
    db.execute(text("ANALYZE orders"))
    db.commit()
    open_order = db.scalar(select(OrderRow.id).where(
        OrderRow.site_id == site_ids[0], OrderRow.status.in_(("open", "in_progress"))
    ).limit(1))
    assert open_order is not None
    db.commit()  # No idle transaction during concurrent HTTP traffic.
    return site_ids, accounts, pw, open_order


async def _async_requests(
    base: str, accounts: list[tuple[str, uuid.UUID]], password: str,
    rows: int, sites_count: int, open_order: uuid.UUID,
) -> tuple[list, float, int, float]:
    """Independent cookie jars and one outstanding request per user, without client threads."""
    clients: list[tuple[httpx.AsyncClient, dict[str, str], uuid.UUID]] = []

    async def request_series(
        client: httpx.AsyncClient, headers: dict[str, str], site: uuid.UUID,
    ) -> tuple[list[float], list[float], int, int, list[float], list[float]]:
        reads: list[float] = []
        writes: list[float] = []
        server_reads: list[float] = []
        server_writes: list[float] = []
        read_errors = write_errors = 0
        for j in range(10):
            offset = [0, rows // sites_count // 2, rows // sites_count - 100][j % 3]
            start = time.perf_counter()
            try:
                response = await client.get("/api/v1/orders", params={
                    "site_id": str(site), "limit": 100, "offset": offset,
                })
                server_reads.append(float(response.headers["Server-Timing"].removeprefix("app;dur=")))
                items = response.json() if response.status_code == 200 else []
                if response.status_code != 200 or len(items) != 100 or any(
                    item["site_id"] != str(site) for item in items
                ):
                    read_errors += 1
            except (httpx.HTTPError, ValueError, KeyError):
                read_errors += 1
            reads.append((time.perf_counter() - start) * 1000)
            if j in (2, 7):
                start = time.perf_counter()
                try:
                    response = await client.post("/api/v1/orders", headers=headers, json={
                        "site_id": str(site), "order_no": f"WRITE-{uuid.uuid4().hex}",
                        "customer_name": "Synthetic load test", "order_date": "2026-12-30",
                        "requested_due_at": "2027-01-02T08:00:00Z", "priority": 3,
                    })
                    server_writes.append(float(response.headers["Server-Timing"].removeprefix("app;dur=")))
                    if response.status_code != 201:
                        write_errors += 1
                except (httpx.HTTPError, ValueError, KeyError):
                    write_errors += 1
                writes.append((time.perf_counter() - start) * 1000)
        return reads, writes, read_errors, write_errors, server_reads, server_writes

    try:
        for email, site in accounts:
            client = httpx.AsyncClient(base_url=base, trust_env=False, timeout=20)
            try:
                response = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
                assert response.status_code == 200, f"Benchmark login status {response.status_code}"
                clients.append((client, {"X-CSRF-Token": response.json()["csrf_token"]}, site))
            except BaseException:
                await client.aclose()
                raise
        started = time.perf_counter()
        results = await asyncio.gather(*(request_series(*client) for client in clients))
        elapsed = time.perf_counter() - started
        client, headers, site = clients[0]
        started = time.perf_counter()
        submit = await client.post("/api/v1/optimization-runs", headers={
            **headers, "Idempotency-Key": uuid.uuid4().hex,
        }, json={
            "site_id": str(site), "plan_name": "Synthetic submission probe",
            "horizon_start": "2026-12-14T05:00:00Z", "horizon_end": "2027-01-10T05:00:00Z",
            "order_ids": [str(open_order)], "max_time_seconds": 3.0,
        })
        submit_ms = (time.perf_counter() - started) * 1000
        if submit.status_code == 202:
            run_id = submit.json()["id"]
            assert (await client.post(f"/api/v1/optimization-runs/{run_id}/cancel", headers=headers)).status_code == 200
        return results, elapsed, submit.status_code, submit_ms
    finally:
        for client, _, _ in clients:
            await client.aclose()


def _run_profile(
    db: Session, base: str, rows: int, sites_count: int, concurrency: int, client_mode: str = "threads",
) -> dict[str, Any]:
    sites, accounts, password, open_order = _seed(db, rows, sites_count, concurrency)
    clients: list[tuple[httpx.Client, dict[str, str], uuid.UUID]] = []
    barrier = Barrier(concurrency)

    def requests(i: int) -> tuple[list[float], list[float], int, int, list[float], list[float]]:
        client, headers, site = clients[i]
        reads: list[float] = []
        writes: list[float] = []
        server_reads: list[float] = []
        server_writes: list[float] = []
        read_errors = write_errors = 0
        barrier.wait(timeout=30)
        for j in range(10):
            # Cover first, middle and deep historical pages on each site's stable index.
            offset = [0, rows // sites_count // 2, rows // sites_count - 100][j % 3]
            start = time.perf_counter()
            try:
                response = client.get("/api/v1/orders", params={"site_id": str(site), "limit":100, "offset":offset})
                server_reads.append(float(response.headers["Server-Timing"].removeprefix("app;dur=")))
                items = response.json() if response.status_code == 200 else []
                if response.status_code != 200 or len(items) != 100 or any(
                    item["site_id"] != str(site) for item in items
                ):
                    read_errors += 1
            except (httpx.HTTPError, ValueError, KeyError):
                read_errors += 1
            reads.append((time.perf_counter() - start) * 1000)
            if j in (2, 7):
                start = time.perf_counter()
                try:
                    response = client.post("/api/v1/orders", headers=headers, json={
                        "site_id": str(site), "order_no": f"WRITE-{uuid.uuid4().hex}",
                        "customer_name": "Synthetic load test", "order_date": "2026-12-30",
                        "requested_due_at": "2027-01-02T08:00:00Z", "priority": 3,
                    })
                    server_writes.append(float(response.headers["Server-Timing"].removeprefix("app;dur=")))
                    if response.status_code != 201:
                        write_errors += 1
                except (httpx.HTTPError, ValueError, KeyError):
                    write_errors += 1
                writes.append((time.perf_counter() - start) * 1000)
        return reads, writes, read_errors, write_errors, server_reads, server_writes

    try:
        if client_mode == "async":
            results, elapsed, submit_status, submit_ms = asyncio.run(
                _async_requests(base, accounts, password, rows, sites_count, open_order)
            )
        else:
            for email, site in accounts:
                client = httpx.Client(base_url=base, trust_env=False, timeout=20)
                try:
                    response = client.post("/api/v1/auth/login", json={"email":email,"password":password})
                    assert response.status_code == 200, f"Benchmark login status {response.status_code}"
                    clients.append((client, {"X-CSRF-Token":response.json()["csrf_token"]}, site))
                except BaseException:
                    client.close()
                    raise
            start = time.perf_counter()
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                results = list(pool.map(requests, range(concurrency)))
            elapsed = time.perf_counter() - start
            client, headers, site = clients[0]
            started = time.perf_counter()
            submit = client.post("/api/v1/optimization-runs", headers={**headers,"Idempotency-Key":uuid.uuid4().hex},json={
                "site_id":str(site), "plan_name":"Synthetic submission probe",
                "horizon_start":"2026-12-14T05:00:00Z","horizon_end":"2027-01-10T05:00:00Z",
                "order_ids":[str(open_order)], "max_time_seconds":3.0,
            })
            submit_ms = (time.perf_counter() - started) * 1000
            submit_status = submit.status_code
            if submit_status == 202:
                run_id = submit.json()["id"]
                assert client.post(f"/api/v1/optimization-runs/{run_id}/cancel",headers=headers).status_code == 200
        read = _summary([v for r in results for v in r[0]], sum(r[2] for r in results), elapsed)
        write = _summary([v for r in results for v in r[1]], sum(r[3] for r in results), elapsed)
        app_read = _summary([v for r in results for v in r[4]], read["errors"], elapsed)
        app_write = _summary([v for r in results for v in r[5]], write["errors"], elapsed)
        plan = db.execute(text("""
            EXPLAIN (ANALYZE, FORMAT JSON)
            SELECT id, order_no, requested_due_at FROM orders
            WHERE site_id = :site AND company_id = (
                SELECT company_id FROM sites WHERE id = :site
            )
            ORDER BY requested_due_at, order_no, id
            LIMIT 100 OFFSET :offset
        """), {"site": sites[0],"offset": rows // sites_count // 2}).scalar_one()
        query = plan[0]
        return {
            "source":"synthetic_only", "historical_order_rows": rows, "sites": sites_count,
            "concurrent_users": concurrency, "client_mode": client_mode, "read":read, "write":write,
            "server_read":app_read, "server_write":app_write,
            "solver_submit":{"status":submit_status,"ms":round(submit_ms,3)},
            "db_explain":{"execution_ms":query["Execution Time"],"planning_ms":query["Planning Time"],"plan":query["Plan"]["Node Type"]},
            "passed":read["errors"] == 0 and write["errors"] == 0 and app_read["p95_ms"] <= 500
                and app_write["p95_ms"] <= 700 and submit_status == 202 and submit_ms <= 1000,
            "end_to_end_passed":read["errors"] == 0 and write["errors"] == 0 and read["p95_ms"] <= 500
                and write["p95_ms"] <= 700 and submit_status == 202 and submit_ms <= 1000,
        }
    finally:
        for client, _, _ in clients:
            client.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", action="store_true", required=True)
    parser.add_argument("--workers", type=int, choices=(1, 2, 4, 6, 8), default=1)
    parser.add_argument("--client-mode", choices=("threads", "async"), default="threads")
    parser.add_argument("--pool-size", type=int, default=None, help="Optional per-process pool size")
    parser.add_argument("--pool-overflow", type=int, default=None, help="Optional per-process overflow")

    args = parser.parse_args()
    assert args.synthetic
    raw_url = os.environ.get("TEST_DATABASE_URL", "")
    url = make_url(raw_url)
    if (
        os.environ.get("APP_ENV", "").lower() == "production"
        or url.host not in ("localhost","127.0.0.1")
        or not (url.database or "").startswith("carpet_benchmark")
        or urlsplit(os.environ.get("TEST_REDIS_URL", "")).hostname not in ("localhost", "127.0.0.1")
    ):
        raise ValueError("Refusing non-ephemeral benchmark target.")
    engine = create_db_engine(raw_url)
    factory = create_session_factory(engine)
    with factory() as db:
        if db.scalar(select(func.count()).select_from(Company)) != 0:
            raise ValueError("Benchmark database must contain no companies.")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    pool_size = args.pool_size if args.pool_size is not None else 20 // args.workers
    pool_overflow = args.pool_overflow if args.pool_overflow is not None else 30 // args.workers
    if not 1 <= pool_size <= 50 or not 0 <= pool_overflow <= 50:
        parser.error("Pool size must be 1–50; overflow must be 0–50")
    env = {**os.environ,"DATABASE_URL":raw_url,"REDIS_URL":os.environ["TEST_REDIS_URL"],
           "APP_ENV":"development","COOKIE_SECURE":"false","SESSION_CSRF_SECRET":secrets.token_hex(32),
           "DB_POOL_SIZE":str(pool_size),"DB_MAX_OVERFLOW":str(pool_overflow)}
    proc = subprocess.Popen([sys.executable,"-m","uvicorn","carpet_planner.api.main:app",
                             "--host","127.0.0.1","--port",str(port),"--workers",str(args.workers),"--no-access-log"],
                            cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        with httpx.Client(base_url=base,trust_env=False,timeout=2) as client:
            for _ in range(120):
                if proc.poll() is not None:
                    raise RuntimeError("Benchmark API exited early")
                with contextlib.suppress(httpx.HTTPError):
                    if client.get("/health/ready").status_code == 200:
                        break
                time.sleep(.25)
            else:
                raise RuntimeError("Benchmark API readiness timeout")
        profiles = []
        with factory() as db:
            for count, site_count, concurrency in [(10_000,1,10),(100_000,5,50)]:
                profiles.append(_run_profile(db,base,count,site_count,concurrency,args.client_mode))
                print(json.dumps(profiles[-1]),file=sys.stderr,flush=True)
        memory: dict[str, dict[str, str]] = {}
        children_file = Path(f"/proc/{proc.pid}/task/{proc.pid}/children")
        pids = [str(proc.pid)] + (children_file.read_text().split() if children_file.exists() else [])
        if len(pids) == 1 and args.workers > 1:
            with contextlib.suppress(OSError, subprocess.CalledProcessError):
                pids.extend(subprocess.check_output(["ps", "--ppid", str(proc.pid), "-o", "pid="], text=True).split())
        for pid in pids:
            status_file = Path(f"/proc/{pid}/status")
            if status_file.exists():
                memory[pid] = {}
                for line in status_file.read_text().splitlines():
                    if line.startswith(("VmRSS:", "VmHWM:")):
                        key, val = line.split(":", 1)
                        memory[pid][key] = val.strip()
        print(json.dumps({"python":platform.python_version(),"cpu_count":os.cpu_count(),
                          "api_process_memory":memory,"workers":args.workers,
                          "pool_size_per_worker":pool_size,"pool_overflow_per_worker":pool_overflow,
                          "profiles":profiles},indent=2))
        return 0 if all(p["passed"] for p in profiles) else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
