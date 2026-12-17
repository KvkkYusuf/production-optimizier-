"""Bounded in-process runtime metrics collector and secret-free HTTP structured logging."""

from __future__ import annotations

import json
import math
import re
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_READ_METHODS = frozenset({"GET", "HEAD"})
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_MAX_ROUTE_KEYS = 128
_MAX_RECENT_ERRORS = 50


def sanitize_request_id(raw: str | None) -> str:
    """Return a validated request ID or generate a fresh UUID4 hex string."""
    if raw is not None:
        candidate = raw.strip()
        if _SAFE_REQUEST_ID_RE.fullmatch(candidate):
            return candidate
    return uuid.uuid4().hex


def compute_percentile(sorted_values: list[float], percentile: float) -> float | None:
    """Compute linear-interpolated percentile (0..100) from pre-sorted values."""
    if not sorted_values:
        return None
    if percentile <= 0:
        return round(sorted_values[0], 3)
    if percentile >= 100:
        return round(sorted_values[-1], 3)

    rank = (percentile / 100.0) * (len(sorted_values) - 1)
    lower_idx = math.floor(rank)
    upper_idx = math.ceil(rank)
    if lower_idx == upper_idx:
        return round(sorted_values[lower_idx], 3)
    weight = rank - lower_idx
    value = sorted_values[lower_idx] * (1.0 - weight) + sorted_values[upper_idx] * weight
    return round(value, 3)


@dataclass(frozen=True)
class LatencySummary:
    """Bounded percentile summary of request latencies in milliseconds."""

    sample_count: int
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    max_ms: float | None


@dataclass(frozen=True)
class RecentErrorEntry:
    """Bounded secret-free summary of a recent HTTP 5xx server failure."""

    timestamp_utc: str
    request_id: str
    method: str
    route_template: str
    status_code: int


@dataclass(frozen=True)
class MetricsSnapshot:
    """Point-in-time snapshot of collected API latency and error counters."""

    uptime_seconds: float
    total_requests: int
    error_4xx: int
    error_5xx: int
    read_latency: LatencySummary
    write_latency: LatencySummary
    per_route_counts: dict[str, int]
    recent_errors: tuple[RecentErrorEntry, ...] = ()


def _summarize_samples(samples: deque[float]) -> LatencySummary:
    if not samples:
        return LatencySummary(
            sample_count=0,
            p50_ms=None,
            p95_ms=None,
            p99_ms=None,
            max_ms=None,
        )
    ordered = sorted(samples)
    return LatencySummary(
        sample_count=len(ordered),
        p50_ms=compute_percentile(ordered, 50.0),
        p95_ms=compute_percentile(ordered, 95.0),
        p99_ms=compute_percentile(ordered, 99.0),
        max_ms=round(ordered[-1], 3),
    )


class RuntimeMetricsCollector:
    """Thread-safe, memory-bounded collector for HTTP latencies and error counts."""

    def __init__(self, max_samples: int = 2048) -> None:
        if max_samples < 1:
            raise ValueError("max_samples must be at least 1.")
        self._lock = threading.Lock()
        self._started_mono = time.monotonic()
        self._read_ms: deque[float] = deque(maxlen=max_samples)
        self._write_ms: deque[float] = deque(maxlen=max_samples)
        self._total_requests = 0
        self._error_4xx = 0
        self._error_5xx = 0
        self._per_route_counts: dict[str, int] = {}
        self._recent_errors: deque[RecentErrorEntry] = deque(maxlen=_MAX_RECENT_ERRORS)

    def record(
        self,
        method: str,
        route_template: str,
        status_code: int,
        duration_ms: float,
        *,
        request_id: str | None = None,
    ) -> None:
        """Record one completed HTTP request without storing PII or unbounded keys."""
        upper_method = method.upper()
        bounded_duration = max(0.0, float(duration_ms))
        route_key = f"{upper_method} {route_template}"

        with self._lock:
            self._total_requests += 1
            if 400 <= status_code < 500:
                self._error_4xx += 1
            elif status_code >= 500:
                self._error_5xx += 1
                self._recent_errors.append(
                    RecentErrorEntry(
                        timestamp_utc=datetime.now(UTC).isoformat(),
                        request_id=request_id or "unknown",
                        method=upper_method,
                        route_template=route_template,
                        status_code=int(status_code),
                    )
                )

            if upper_method in _READ_METHODS:
                self._read_ms.append(bounded_duration)
            elif upper_method in _WRITE_METHODS:
                self._write_ms.append(bounded_duration)

            if route_key in self._per_route_counts:
                self._per_route_counts[route_key] += 1
            elif len(self._per_route_counts) < _MAX_ROUTE_KEYS:
                self._per_route_counts[route_key] = 1
            else:
                self._per_route_counts["__other__"] = (
                    self._per_route_counts.get("__other__", 0) + 1
                )

    def snapshot(self) -> MetricsSnapshot:
        """Return a consistent snapshot of all collected counters and percentiles."""
        with self._lock:
            return MetricsSnapshot(
                uptime_seconds=round(max(0.0, time.monotonic() - self._started_mono), 3),
                total_requests=self._total_requests,
                error_4xx=self._error_4xx,
                error_5xx=self._error_5xx,
                read_latency=_summarize_samples(self._read_ms),
                write_latency=_summarize_samples(self._write_ms),
                per_route_counts=dict(self._per_route_counts),
                recent_errors=tuple(self._recent_errors),
            )


def format_structured_request_log(
    *,
    request_id: str,
    method: str,
    path: str,
    status_code: int,
    duration_ms: float,
) -> str:
    """Format a single-line JSON log record without query strings, cookies, PII, or secrets."""
    level = "error" if status_code >= 500 else "warning" if status_code >= 400 else "info"
    payload = {
        "ts": datetime.now(UTC).isoformat(),
        "level": level,
        "event": "http_request",
        "request_id": request_id,
        "method": method.upper(),
        "path": path,
        "status_code": int(status_code),
        "duration_ms": round(max(0.0, float(duration_ms)), 3),
    }
    return json.dumps(payload, ensure_ascii=True, separators=(",", ":"))
