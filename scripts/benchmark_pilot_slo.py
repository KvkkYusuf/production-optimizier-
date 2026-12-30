"""Reproducible synthetic load, API latency SLO, and CP-SAT scalability benchmark.

All measurements produced by this script use synthetic benchmark inputs derived from
``data/demo`` and MUST NOT be presented as real factory KPI baselines.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import platform
import sys
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from carpet_planner.api.demo_service import DEMO_PLAN_START_UTC, DEMO_SITE_TIMEZONE
from carpet_planner.api.main import create_app
from carpet_planner.integrations import load_demo_dataset
from carpet_planner.observability.metrics import compute_percentile
from carpet_planner.optimization.cpsat_scheduler import CpSatConfig, solve_cpsat
from carpet_planner.planning.models import Order, PlanningDataset
from carpet_planner.planning.schedule import ScheduleConfig

SYNTHETIC_BENCHMARK_SOURCE = "synthetic_benchmark_not_real_factory"
SYNTHETIC_BENCHMARK_DISCLAIMER = (
    "Sentetik yuk testi verisidir; gercek fabrika KPI olcumu degildir."
)


def build_scaled_synthetic_dataset(
    base_dataset: PlanningDataset,
    *,
    target_orders: int,
) -> PlanningDataset:
    """Clone demo orders deterministically to construct a synthetic load dataset."""
    if target_orders < 1:
        raise ValueError("target_orders must be at least 1.")
    if not base_dataset.orders:
        raise ValueError("base_dataset must contain at least one order.")

    base_orders = base_dataset.orders
    scaled_orders: list[Order] = []
    for idx in range(target_orders):
        template = base_orders[idx % len(base_orders)]
        cycle = idx // len(base_orders)
        scaled_orders.append(
            dataclasses.replace(
                template,
                order_no=f"SYN-{idx + 1:04d}",
                requested_due_at_utc=template.requested_due_at_utc + timedelta(hours=12 * cycle),
            )
        )

    return dataclasses.replace(
        base_dataset,
        orders=tuple(scaled_orders),
        is_demo_data=True,
    )


def summarize_latencies(samples_ms: list[float]) -> dict[str, float | int | None]:
    """Compute count, p50, p95, p99, and max latencies (ms) from a sample list."""
    if not samples_ms:
        return {
            "count": 0,
            "p50_ms": None,
            "p95_ms": None,
            "p99_ms": None,
            "max_ms": None,
        }
    ordered = sorted(float(v) for v in samples_ms)
    return {
        "count": len(ordered),
        "p50_ms": compute_percentile(ordered, 50.0),
        "p95_ms": compute_percentile(ordered, 95.0),
        "p99_ms": compute_percentile(ordered, 99.0),
        "max_ms": round(ordered[-1], 3),
    }


def evaluate_slo_targets(
    *,
    read_p95_ms: float | None,
    write_p95_ms: float | None,
    solver_runtime_s: float,
    solver_limit_s: float,
) -> dict[str, bool | None]:
    """Evaluate measured metrics against docs/04_PERFORMANCE_SLOS.md section 1 targets."""
    read_ok = read_p95_ms is not None and read_p95_ms <= 500.0
    write_ok = None if write_p95_ms is None else write_p95_ms <= 700.0
    solver_ok = solver_runtime_s <= (solver_limit_s + 5.0)
    return {
        "read_p95_under_500ms": read_ok,
        "write_p95_under_700ms": write_ok,
        "solver_bounded_runtime": solver_ok,
        "all_passed": False if not read_ok or not solver_ok or write_ok is False else write_ok,
    }


def _benchmark_read_endpoints(
    *,
    total_requests: int,
    concurrency: int,
) -> dict[str, Any]:
    app = create_app()
    paths = ["/health", "/api/v1/demo/dataset"]

    def _run_chunk(worker_idx: int, indices: list[int]) -> tuple[list[float], int]:
        latencies: list[float] = []
        errors = 0
        with TestClient(app) as client:
            for req_idx in indices:
                path = paths[(req_idx + worker_idx) % len(paths)]
                started = time.perf_counter()
                resp = client.get(path)
                latencies.append((time.perf_counter() - started) * 1000.0)
                if resp.status_code >= 400:
                    errors += 1
        return latencies, errors

    buckets: list[list[int]] = [[] for _ in range(concurrency)]
    for i in range(total_requests):
        buckets[i % concurrency].append(i)

    started_wall = time.perf_counter()
    started_cpu = time.process_time()
    all_latencies: list[float] = []
    total_errors = 0
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [
            pool.submit(_run_chunk, worker_idx, chunk)
            for worker_idx, chunk in enumerate(buckets)
            if chunk
        ]
        for fut in futures:
            lat, err = fut.result()
            all_latencies.extend(lat)
            total_errors += err
    wall_seconds = max(1e-6, time.perf_counter() - started_wall)
    cpu_seconds = max(0.0, time.process_time() - started_cpu)

    summary = summarize_latencies(all_latencies)
    summary["error_count"] = total_errors
    summary["throughput_rps"] = round(total_requests / wall_seconds, 2)
    summary["wall_seconds"] = round(wall_seconds, 3)
    summary["cpu_seconds"] = round(cpu_seconds, 3)
    return summary


def _benchmark_compare_endpoint(
    *,
    total_writes: int,
    concurrency: int,
) -> dict[str, Any]:
    app = create_app()

    def _run_chunk(indices: list[int]) -> tuple[list[float], int]:
        latencies: list[float] = []
        errors = 0
        with TestClient(app) as client:
            for _ in indices:
                started = time.perf_counter()
                resp = client.post(
                    "/api/v1/demo/compare",
                    json={"max_time_seconds": 2.0, "include_downtime": False},
                )
                latencies.append((time.perf_counter() - started) * 1000.0)
                if resp.status_code >= 400:
                    errors += 1
        return latencies, errors

    buckets: list[list[int]] = [[] for _ in range(concurrency)]
    for i in range(total_writes):
        buckets[i % concurrency].append(i)

    started_wall = time.perf_counter()
    started_cpu = time.process_time()
    all_latencies: list[float] = []
    total_errors = 0
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(_run_chunk, chunk) for chunk in buckets if chunk]
        for fut in futures:
            lat, err = fut.result()
            all_latencies.extend(lat)
            total_errors += err
    wall_seconds = max(1e-6, time.perf_counter() - started_wall)
    cpu_seconds = max(0.0, time.process_time() - started_cpu)

    summary = summarize_latencies(all_latencies)
    summary["error_count"] = total_errors
    summary["throughput_rps"] = round(total_writes / wall_seconds, 2)
    summary["wall_seconds"] = round(wall_seconds, 3)
    summary["cpu_seconds"] = round(cpu_seconds, 3)
    return summary


def _benchmark_solver(
    *,
    target_orders: int,
    solver_time_limit: float,
) -> dict[str, Any]:
    loaded = load_demo_dataset(REPO_ROOT / "data" / "demo")
    if not loaded.is_valid or loaded.dataset is None:
        raise RuntimeError(f"Failed to load demo dataset: {loaded.format_report()}")

    synthetic_dataset = build_scaled_synthetic_dataset(
        loaded.dataset,
        target_orders=target_orders,
    )
    horizon_days = max(60, 14 + target_orders * 2)
    schedule_cfg = ScheduleConfig(
        plan_start_utc=DEMO_PLAN_START_UTC,
        site_timezone=DEMO_SITE_TIMEZONE,
        horizon_days=horizon_days,
        include_downtime=False,
    )
    solver_cfg = CpSatConfig(max_time_seconds=solver_time_limit)

    tracemalloc.start()
    started = time.perf_counter()
    started_cpu = time.process_time()
    result = solve_cpsat(synthetic_dataset, schedule_cfg, solver_cfg)
    wall_seconds = time.perf_counter() - started
    cpu_seconds = max(0.0, time.process_time() - started_cpu)
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    gap_pct: float | None = None
    if result.status == "OPTIMAL":
        gap_pct = 0.0
    elif result.objective_value is not None and result.best_objective_bound is not None:
        denom = max(1.0, abs(result.objective_value))
        gap_pct = round(abs(result.objective_value - result.best_objective_bound) / denom * 100.0, 3)

    return {
        "target_orders": target_orders,
        "horizon_days": horizon_days,
        "status": result.status,
        "solver_status": result.solver_status,
        "solution_source": result.solution_source,
        "wall_runtime_seconds": round(wall_seconds, 3),
        "cpu_seconds": round(cpu_seconds, 3),
        "solve_time_seconds": round(result.solve_time_seconds, 3),
        "objective_value": result.objective_value,
        "best_objective_bound": result.best_objective_bound,
        "gap_percent": gap_pct,
        "scheduled_operations": len(result.plan.operations) if result.plan is not None else 0,
        "peak_traced_memory_mib": round(peak_bytes / (1024 * 1024), 3),
    }


def _benchmark_database_probes(db_url: str, *, iterations: int = 30) -> dict[str, Any]:
    from carpet_planner.db.base import create_db_engine
    from sqlalchemy import text
    from sqlalchemy.exc import SQLAlchemyError

    engine = create_db_engine(db_url)
    latencies: list[float] = []
    errors = 0
    started_wall = time.perf_counter()
    try:
        with engine.connect() as conn:
            for _ in range(iterations):
                started = time.perf_counter()
                try:
                    conn.execute(text("SELECT 1"))
                    conn.execute(text("SELECT count(*) FROM production_plans"))
                except (SQLAlchemyError, OSError, RuntimeError):
                    errors += 1
                finally:
                    latencies.append((time.perf_counter() - started) * 1000.0)
    finally:
        engine.dispose()

    wall_seconds = max(1e-6, time.perf_counter() - started_wall)
    summary = summarize_latencies(latencies)
    summary["status"] = "ok" if errors == 0 else "errors"
    summary["error_count"] = errors
    summary["throughput_rps"] = round(iterations / wall_seconds, 2)
    summary["wall_seconds"] = round(wall_seconds, 3)
    return summary


def _render_markdown(report: dict[str, Any]) -> str:
    env = report["environment"]
    read_stats = report["read_api"]
    solver_stats = report["solver"]
    db_probe = report["database_probe"]
    slo = report["slo_evaluation"]
    lines = [
        "# Sentetik SLO ve Yük Kıyaslama Raporu",
        "",
        f"> [!WARNING]\n> {report['disclaimer']}",
        "",
        "## Ortam",
        f"- OS / Python: `{env['platform']}` / `Python {env['python_version']}`",
        f"- CPU çekirdek: `{env['cpu_count']}`",
        f"- Eşzamanlılık / Okuma isteği: `{env['concurrency']}` / `{env['read_requests']}`",
        "",
        "## Okuma API (`GET /health`, `GET /api/v1/demo/dataset`)",
        f"- p50: `{read_stats['p50_ms']} ms` | p95: `{read_stats['p95_ms']} ms` | p99: `{read_stats['p99_ms']} ms`",
        f"- Throughput: `{read_stats['throughput_rps']} req/s` | CPU: `{read_stats['cpu_seconds']} s` | Hata: `{read_stats['error_count']}`",
        "",
        "## CP-SAT Sentetik Ölçekleme",
        f"- Sipariş sayısı: `{solver_stats['target_orders']}` | Durum: `{solver_stats['status']}`",
        f"- Ham solver durumu: `{solver_stats['solver_status']}` | Çözüm kaynağı: `{solver_stats['solution_source']}`",
        f"- Süre: `{solver_stats['wall_runtime_seconds']} s` | CPU: `{solver_stats['cpu_seconds']} s` | Gap: `{solver_stats['gap_percent']}%` | Peak RAM (tracemalloc): `{solver_stats['peak_traced_memory_mib']} MiB`",
        "",
        "## Veritabanı Havuz Probu",
        (
            f"- Durum: `{db_probe['status']}` | p50: `{db_probe.get('p50_ms')} ms` | p95: `{db_probe.get('p95_ms')} ms` | p99: `{db_probe.get('p99_ms')} ms`"
            if db_probe.get("status") != "skipped_no_db_url"
            else "- Durum: `skipped_no_db_url` (`--db-url` veya `--include-db` verilmedi)"
        ),
        "",
        "## SLO Değerlendirmesi (`docs/04_PERFORMANCE_SLOS.md` §1)",
        f"- Okuma API p95 <= 500 ms: `{'PASS' if slo['read_p95_under_500ms'] else 'FAIL'}`",
        (
            f"- Yazma/Compare p95 <= 700 ms: `{'PASS' if slo['write_p95_under_700ms'] else 'FAIL'}`"
            if report['write_compare_api'] is not None else "- Yazma/Compare: ölçülmedi."
        ),
        f"- Solver sınırlı çalışma süresi: `{'PASS' if slo['solver_bounded_runtime'] else 'FAIL'}`",
    ]
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI options for synthetic SLO benchmarking."""
    parser = argparse.ArgumentParser(description="Run synthetic API & CP-SAT SLO benchmark.")
    parser.add_argument("--requests", type=int, default=60, help="Total concurrent read calls.")
    parser.add_argument(
        "--writes",
        type=int,
        default=0,
        help="Optional number of /api/v1/demo/compare calls to benchmark.",
    )
    parser.add_argument("--concurrency", type=int, default=4, help="Worker thread count.")
    parser.add_argument("--orders", type=int, default=12, help="Synthetic order count for solver.")
    parser.add_argument(
        "--solver-time-limit",
        type=float,
        default=5.0,
        help="CP-SAT max time limit in seconds.",
    )
    parser.add_argument("--db-url", type=str, default="", help="Optional PostgreSQL URL to probe.")
    parser.add_argument(
        "--include-db",
        action="store_true",
        help="Probe TEST_DATABASE_URL when --db-url is omitted.",
    )
    parser.add_argument("--markdown-out", type=Path, help="Optional Markdown report output path.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run synthetic benchmark suite and print structured JSON output."""
    args = parse_args(argv)
    read_stats = _benchmark_read_endpoints(
        total_requests=max(1, args.requests),
        concurrency=max(1, args.concurrency),
    )
    write_stats = (
        _benchmark_compare_endpoint(
            total_writes=args.writes,
            concurrency=max(1, args.concurrency),
        )
        if args.writes > 0
        else None
    )
    solver_stats = _benchmark_solver(
        target_orders=max(1, args.orders),
        solver_time_limit=max(0.5, args.solver_time_limit),
    )

    resolved_db_url = args.db_url.strip()
    if not resolved_db_url and args.include_db:
        resolved_db_url = os.environ.get("TEST_DATABASE_URL", "").strip()
    db_probe_stats = (
        _benchmark_database_probes(resolved_db_url)
        if resolved_db_url
        else {"status": "skipped_no_db_url"}
    )

    read_p95 = read_stats.get("p95_ms")
    write_p95 = write_stats.get("p95_ms") if write_stats is not None else None
    slo = evaluate_slo_targets(
        read_p95_ms=float(read_p95) if isinstance(read_p95, int | float) else None,
        write_p95_ms=float(write_p95) if isinstance(write_p95, int | float) else None,
        solver_runtime_s=float(solver_stats["wall_runtime_seconds"]),
        solver_limit_s=max(0.5, args.solver_time_limit),
    )

    total_cpu_seconds = round(
        float(read_stats["cpu_seconds"])
        + (float(write_stats["cpu_seconds"]) if write_stats is not None else 0.0)
        + float(solver_stats["cpu_seconds"]),
        3,
    )

    report: dict[str, Any] = {
        "data_source": SYNTHETIC_BENCHMARK_SOURCE,
        "disclaimer": SYNTHETIC_BENCHMARK_DISCLAIMER,
        "environment": {
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "cpu_count": os.cpu_count() or 1,
            "concurrency": max(1, args.concurrency),
            "read_requests": max(1, args.requests),
            "write_requests": max(0, args.writes),
        },
        "read_api": read_stats,
        "write_compare_api": write_stats,
        "solver": solver_stats,
        "database_probe": db_probe_stats,
        "resource_usage": {
            "total_cpu_seconds": total_cpu_seconds,
            "solver_peak_traced_memory_mib": solver_stats["peak_traced_memory_mib"],
        },
        "slo_evaluation": slo,
    }

    if args.markdown_out is not None:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(_render_markdown(report), encoding="utf-8")

    print(json.dumps(report, indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
