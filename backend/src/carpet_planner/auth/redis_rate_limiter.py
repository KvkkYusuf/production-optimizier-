"""Shared production rate limits; Redis server time and atomic multi-key reservations."""
from __future__ import annotations

import hashlib
import hmac
import os
import uuid
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

import redis
from redis.exceptions import RedisError

from carpet_planner.auth.rate_limiter import (
    LoginRateLimiter,
    RateLimitExceededError,
    ScopedRateLimiter,
)


class RateLimitBackendUnavailable(RuntimeError):
    """Fail closed rather than falling back to per-process counters."""


def validate_production_redis_url(url: str) -> None:
    parsed = urlsplit(url)
    options = parse_qs(parsed.query, keep_blank_values=True)
    if (
        parsed.scheme != "rediss" or not parsed.password
        or options.get("ssl_cert_reqs", ["required"]) != ["required"]
        or options.get("ssl_check_hostname", ["true"]) not in (["true"], ["1"])
    ):
        raise RuntimeError("Production Redis requires authenticated rediss with certificate verification.")


# Redis TIME is shared across processes. Check all keys before reserving either,
# then reserve atomically; unique members allow simultaneous calls in the same ms.
_RESERVE = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local window = tonumber(ARGV[1])
local retry = 0
for i,key in ipairs(KEYS) do
  redis.call('ZREMRANGEBYSCORE', key, '-inf', now-window)
  if redis.call('ZCARD', key) >= tonumber(ARGV[i+2]) then
    local first = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    retry = math.max(retry, math.ceil((tonumber(first[2])+window-now)/1000))
  end
end
if retry > 0 then return retry end
for i,key in ipairs(KEYS) do
  redis.call('ZADD', key, now, ARGV[2])
  redis.call('PEXPIRE', key, window)
end
return 0
"""


class RedisRateLimitBackend:
    def __init__(self, secret: bytes, *, client: redis.Redis | None = None) -> None:
        self._secret = secret
        self._client = client

    def _get_client(self) -> redis.Redis:
        if self._client is None:
            url = os.environ.get("REDIS_URL", "")
            validate_production_redis_url(url)
            self._client = redis.Redis.from_url(
                url, socket_connect_timeout=2.0, socket_timeout=2.0,
            )
        return self._client

    def ping(self) -> None:
        try:
            if not self._get_client().ping():
                raise RateLimitBackendUnavailable("Rate limit service unavailable.")
        except (RedisError, RuntimeError, ValueError, OSError) as exc:
            raise RateLimitBackendUnavailable("Rate limit service unavailable.") from exc

    def _key(self, namespace: str, identity: str) -> str:
        digest = hmac.new(self._secret, identity.encode(), hashlib.sha256).hexdigest()
        return f"carpet:limit:{namespace}:{digest}"

    def reserve(self, namespace: str, identities: list[str], limits: list[int], window: int) -> None:
        keys = [self._key(namespace, identity) for identity in identities]
        try:
            result = cast(Any, self._get_client().eval(
                _RESERVE, len(keys), *keys, str(window * 1000), uuid.uuid4().hex, *(str(limit) for limit in limits)
            ))
            retry = int(result)
        except (RedisError, RuntimeError, ValueError, OSError) as exc:
            raise RateLimitBackendUnavailable("Rate limit service unavailable.") from exc
        if retry > 0:
            raise RateLimitExceededError(retry)


class RedisLoginRateLimiter(LoginRateLimiter):
    """Reserve before verification: all attempts count, including successful logins."""

    def __init__(self, backend: RedisRateLimitBackend) -> None:
        self._backend = backend

    def check(self, client_ip: str, normalized_email: str) -> None:
        self._backend.reserve(
            "login",
            [f"identity:{client_ip}\x00{normalized_email}", f"ip:{client_ip}", f"account:{normalized_email}"],
            [5, 20, 20], 300,
        )

    def record_failure(self, client_ip: str, normalized_email: str) -> None:
        pass

    def record_success(self, client_ip: str, normalized_email: str) -> None:
        # Do not clear a shared reservation on success, which would permit races.
        pass


class RedisScopedRateLimiter(ScopedRateLimiter):
    def __init__(
        self, backend: RedisRateLimitBackend, namespace: str, *, max_requests: int,
        window_seconds: int = 300,
    ) -> None:
        self._backend = backend
        self._namespace = namespace
        self._maximum = max_requests
        self._seconds = window_seconds

    def consume(self, client_ip: str, actor_key: str) -> None:
        # Actor quota is independent of source IP, so rotating IP cannot bypass it.
        self._backend.reserve(self._namespace, [actor_key], [self._maximum], self._seconds)
