"""In-memory thread-safe sliding-window login rate limiter."""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from collections.abc import Callable


class RateLimitExceededError(Exception):
    """Raised when login or endpoint attempts exceed configured rate limits."""

    def __init__(self, retry_after_seconds: int, message: str = "Too many requests") -> None:
        self.retry_after_seconds = max(1, retry_after_seconds)
        super().__init__(message)


class LoginRateLimiter:
    """Sliding-window rate limiter keyed by (client_ip, email) and client_ip."""

    def __init__(
        self,
        *,
        max_attempts_per_identity: int = 5,
        max_attempts_per_ip: int = 20,
        window_seconds: int = 300,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_attempts_per_identity < 1:
            raise ValueError("max_attempts_per_identity must be >= 1")
        if max_attempts_per_ip < 1:
            raise ValueError("max_attempts_per_ip must be >= 1")
        if window_seconds < 1:
            raise ValueError("window_seconds must be >= 1")

        self._max_identity = max_attempts_per_identity
        self._max_ip = max_attempts_per_ip
        self._window = float(window_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._identity_buckets: dict[tuple[str, str], deque[float]] = {}
        self._ip_buckets: dict[str, deque[float]] = {}
        self._op_count = 0

    def _prune_bucket(self, bucket: deque[float], cutoff: float) -> None:
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    def _maybe_prune_all(self, cutoff: float) -> None:
        self._op_count += 1
        if self._op_count % 128 != 0:
            return
        for id_key in list(self._identity_buckets):
            bucket = self._identity_buckets[id_key]
            self._prune_bucket(bucket, cutoff)
            if not bucket:
                del self._identity_buckets[id_key]
        for ip_key in list(self._ip_buckets):
            bucket = self._ip_buckets[ip_key]
            self._prune_bucket(bucket, cutoff)
            if not bucket:
                del self._ip_buckets[ip_key]

    def check(self, client_ip: str, normalized_email: str) -> None:
        """Raise RateLimitExceededError if either identity or IP window is exhausted."""
        now = self._clock()
        cutoff = now - self._window
        with self._lock:
            self._maybe_prune_all(cutoff)
            id_bucket = self._identity_buckets.get((client_ip, normalized_email))
            if id_bucket is not None:
                self._prune_bucket(id_bucket, cutoff)
                if len(id_bucket) >= self._max_identity:
                    retry_after = math.ceil(self._window - (now - id_bucket[0]))
                    raise RateLimitExceededError(retry_after)
                if not id_bucket:
                    del self._identity_buckets[(client_ip, normalized_email)]

            ip_bucket = self._ip_buckets.get(client_ip)
            if ip_bucket is not None:
                self._prune_bucket(ip_bucket, cutoff)
                if len(ip_bucket) >= self._max_ip:
                    retry_after = math.ceil(self._window - (now - ip_bucket[0]))
                    raise RateLimitExceededError(retry_after)
                if not ip_bucket:
                    del self._ip_buckets[client_ip]

    def record_failure(self, client_ip: str, normalized_email: str) -> None:
        """Record a failed login attempt against both identity and IP buckets."""
        now = self._clock()
        cutoff = now - self._window
        with self._lock:
            id_key = (client_ip, normalized_email)
            id_bucket = self._identity_buckets.setdefault(id_key, deque())
            self._prune_bucket(id_bucket, cutoff)
            id_bucket.append(now)

            ip_bucket = self._ip_buckets.setdefault(client_ip, deque())
            self._prune_bucket(ip_bucket, cutoff)
            ip_bucket.append(now)

    def record_success(self, client_ip: str, normalized_email: str) -> None:
        """Clear identity-specific failure history after a successful login."""
        with self._lock:
            self._identity_buckets.pop((client_ip, normalized_email), None)


class ScopedRateLimiter:
    """Thread-safe sliding-window rate limiter keyed by (client_ip, actor_key)."""

    def __init__(
        self,
        *,
        max_requests: int = 30,
        window_seconds: int = 300,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be >= 1")
        if window_seconds < 1:
            raise ValueError("window_seconds must be >= 1")

        self._max_requests = max_requests
        self._window = float(window_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = {}
        self._op_count = 0

    def consume(self, client_ip: str, actor_key: str) -> None:
        """Record one request and raise RateLimitExceededError if quota is exhausted."""
        now = self._clock()
        cutoff = now - self._window
        key = (client_ip, actor_key)
        with self._lock:
            self._op_count += 1
            if self._op_count % 128 == 0:
                for bucket_key in list(self._buckets):
                    b = self._buckets[bucket_key]
                    while b and b[0] <= cutoff:
                        b.popleft()
                    if not b:
                        del self._buckets[bucket_key]

            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._max_requests:
                retry_after = math.ceil(self._window - (now - bucket[0]))
                raise RateLimitExceededError(retry_after, "Too many import requests")
            bucket.append(now)
