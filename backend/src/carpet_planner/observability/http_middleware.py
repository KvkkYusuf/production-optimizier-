"""ASGI-native request instrumentation without task groups or response buffering."""

from __future__ import annotations

import logging
import time

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from carpet_planner.observability.metrics import (
    RuntimeMetricsCollector,
    format_structured_request_log,
    sanitize_request_id,
)

_LOGGER = logging.getLogger("carpet_planner.http")


class SecurityObservabilityMiddleware:
    """Preserve response hardening and metrics at response start, with no stream wrapping."""

    def __init__(self, app: ASGIApp, *, metrics: RuntimeMetricsCollector, cookie_secure: bool) -> None:
        self.app = app
        self.metrics = metrics
        self.cookie_secure = cookie_secure

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = sanitize_request_id(Headers(scope=scope).get("X-Request-ID"))
        scope.setdefault("state", {})["request_id"] = request_id
        started = time.perf_counter()
        recorded = False

        def record(status_code: int) -> float:
            duration_ms = (time.perf_counter() - started) * 1000.0
            route = scope.get("route")
            template = str(getattr(route, "path", "__unmatched__"))
            self.metrics.record(scope["method"], template, status_code, duration_ms, request_id=request_id)
            # Never log a raw unmatched URL or concrete path parameters.
            log = _LOGGER.error if status_code >= 500 else _LOGGER.info
            log(format_structured_request_log(
                request_id=request_id, method=scope["method"], path=template,
                status_code=status_code, duration_ms=duration_ms,
            ))
            return duration_ms

        async def send_response(message: Message) -> None:
            nonlocal recorded
            if message["type"] == "http.response.start":
                duration_ms = record(message["status"])
                recorded = True
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["Server-Timing"] = f"app;dur={duration_ms:.3f}"
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
                if self.cookie_secure:
                    headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
                if scope["path"].startswith(("/api/", "/health")):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        try:
            await self.app(scope, receive, send_response)
        except Exception:
            if not recorded:
                record(500)
            raise
