"""Automated end-to-end live-HTTP rehearsal of the 5-minute demo scenario."""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_health(
    client: httpx.Client,
    proc: subprocess.Popen[str],
    timeout_seconds: float = 15.0,
) -> dict[str, Any]:
    deadline = time.perf_counter() + timeout_seconds
    last_error: str | None = None
    while time.perf_counter() < deadline:
        exit_code = proc.poll()
        if exit_code is not None:
            _, stderr_out = proc.communicate(timeout=2)
            raise RuntimeError(
                f"Backend uvicorn exited early with code {exit_code}: {stderr_out.strip()}"
            )
        try:
            resp = client.get("/health")
            if resp.status_code == 200:
                payload = resp.json()
                assert isinstance(payload, dict)
                return payload
            last_error = f"HTTP {resp.status_code}"
        except httpx.HTTPError as exc:
            last_error = str(exc)
        time.sleep(0.2)
    raise RuntimeError(f"Backend /health did not become ready within {timeout_seconds}s: {last_error}")


def run_rehearsal() -> None:
    port = _pick_free_port()
    base_url = f"http://127.0.0.1:{port}"
    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "carpet_planner.api.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]
    proc = subprocess.Popen(
        cmd,
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        with httpx.Client(base_url=base_url, timeout=30.0, trust_env=False) as client:
            t0 = time.perf_counter()
            health = _wait_for_health(client, proc)
            assert health["status"] == "ok"
            assert health["mode"] == "demo"
            assert "Demo verisi" in health["data_disclaimer"]
            print(f"[1/4] GET /health OK ({time.perf_counter() - t0:.2f}s) -> mode={health['mode']}")

            t1 = time.perf_counter()
            ds_resp = client.get("/api/v1/demo/dataset")
            assert ds_resp.status_code == 200, ds_resp.text
            ds = ds_resp.json()
            assert ds["is_demo_data"] is True
            assert "Demo verisi" in ds["data_disclaimer"]
            assert ds["machine_count"] == 6
            assert ds["order_count"] == 26
            assert len(ds["warnings"]) >= 3
            print(
                f"[2/4] GET /api/v1/demo/dataset OK ({time.perf_counter() - t1:.2f}s) -> "
                f"{ds['machine_count']} machines, {ds['order_count']} orders, "
                f"{len(ds['warnings'])} warnings"
            )

            t2 = time.perf_counter()
            cmp_resp = client.post(
                "/api/v1/demo/compare",
                json={"max_time_seconds": 6.0, "include_downtime": False},
            )
            assert cmp_resp.status_code == 200, cmp_resp.text
            cmp_data = cmp_resp.json()
            assert cmp_data["is_demo_data"] is True
            assert "Demo verisi" in cmp_data["data_disclaimer"]
            assert cmp_data["optimized_status"] in {"OPTIMAL", "FEASIBLE"}
            assert cmp_data["baseline_plan"]["is_draft"] is True
            assert len(cmp_data["baseline_plan"]["operations"]) == 52
            assert cmp_data["optimized_plan"] is not None
            assert cmp_data["optimized_plan"]["is_draft"] is True
            assert len(cmp_data["optimized_plan"]["operations"]) == 52
            assert "oee" in cmp_data["baseline_kpi"]["unavailable_kpis"]
            deltas = cmp_data["deltas"]
            assert deltas is not None
            assert deltas["weighted_lateness"]["delta"] <= 0
            assert deltas["setup_minutes"]["delta"] <= 0
            if cmp_data["solution_source"] == "edd_fallback":
                assert cmp_data["optimized_plan"]["algorithm"] == "EDD"
            print(
                f"[3/4] POST /api/v1/demo/compare OK ({time.perf_counter() - t2:.2f}s) -> "
                f"status={cmp_data['optimized_status']}, "
                f"solver_status={cmp_data['solver_status']}, source={cmp_data['solution_source']}, "
                f"setup_delta={deltas['setup_minutes']['delta']} min, "
                f"weighted_late_delta={deltas['weighted_lateness']['delta']} min"
            )

            t3 = time.perf_counter()
            res_resp = client.post(
                "/api/v1/demo/reschedule",
                json={"max_time_seconds": 6.0, "deviation_weight": 10},
            )
            assert res_resp.status_code == 200, res_resp.text
            res_data = res_resp.json()
            assert res_data["is_demo_data"] is True
            assert "Demo verisi" in res_data["data_disclaimer"]
            assert res_data["status"] in {"OPTIMAL", "FEASIBLE"}
            assert res_data["downtimes_applied"][0]["machine_code"] == "L03"
            summary = res_data["summary"]
            assert summary["completed_count"] > 0
            assert res_data["rescheduled_plan"] is not None
            assert res_data["rescheduled_plan"]["is_draft"] is True
            assert len(res_data["rescheduled_plan"]["operations"]) == 52
            print(
                f"[4/4] POST /api/v1/demo/reschedule OK ({time.perf_counter() - t3:.2f}s) -> "
                f"status={res_data['status']}, "
                f"completed_frozen={summary['completed_count']}, "
                f"reassigned={summary['reassigned_count']}, "
                f"shifted={summary['shifted_count']}"
            )
            print("REHEARSAL PASSED: All 4 demo steps verified end-to-end.")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


if __name__ == "__main__":
    run_rehearsal()
