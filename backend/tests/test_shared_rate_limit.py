"""Shared limit tests: true separate Python processes use the same Redis atomic quota."""
from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
import redis

from carpet_planner.auth.rate_limiter import RateLimitExceededError
from carpet_planner.auth.redis_rate_limiter import (
    RateLimitBackendUnavailable,
    RedisLoginRateLimiter,
    RedisRateLimitBackend,
    RedisScopedRateLimiter,
    validate_production_redis_url,
)


def test_rate_limit_backend_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379")
    limiter = RedisScopedRateLimiter(RedisRateLimitBackend(b"synthetic"), "test", max_requests=2)
    with pytest.raises(RateLimitBackendUnavailable, match="unavailable"):
        limiter.consume("127.0.0.1", "actor")


def test_real_redis_shared_rate_limits_multiprocess() -> None:
    redis_url = os.environ.get("TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("TEST_REDIS_URL is not configured")
    identity = uuid.uuid4().hex
    command = '''
import os
import redis
from carpet_planner.auth.redis_rate_limiter import RedisRateLimitBackend, RedisScopedRateLimiter
from carpet_planner.auth.rate_limiter import RateLimitExceededError
backend = RedisRateLimitBackend(bytes.fromhex(os.environ["TEST_SCOPE"]), client=redis.Redis.from_url(os.environ["TEST_REDIS_URL"]))
limiter = RedisScopedRateLimiter(backend, "process_test", max_requests=10, window_seconds=20)
accepted = 0
for i in range(10):
    try:
        limiter.consume(str(i), "one_actor")
        accepted += 1
    except RateLimitExceededError:
        pass
print(accepted)
'''
    env = {**os.environ, "TEST_SCOPE": identity}
    workers = [
        subprocess.Popen([sys.executable, "-c", command], env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, cwd=Path(__file__).resolve().parents[2])
        for _ in range(2)
    ]
    outputs = []
    try:
        for process in workers:
            stdout, _ = process.communicate(timeout=30)
            assert process.returncode == 0
            outputs.append(int(stdout.strip()))
    finally:
        for process in workers:
            if process.poll() is None:
                process.kill()
                process.wait()
    assert sum(outputs) == 10

    backend = RedisRateLimitBackend(bytes.fromhex(identity), client=redis.Redis.from_url(redis_url))
    login = RedisLoginRateLimiter(backend)
    for _ in range(5):
        login.check("ip", "synthetic@example.invalid")
        login.record_success("ip", "synthetic@example.invalid")
    with pytest.raises(RateLimitExceededError):
        RedisLoginRateLimiter(backend).check("ip", "synthetic@example.invalid")

    # Distributed attempts cannot bypass the account ceiling, and rejected attempts
    # must not consume an unrelated account/IP's reservation.
    email = "distributed@example.invalid"
    for i in range(20):
        RedisLoginRateLimiter(backend).check(f"address-{i}", email)
    with pytest.raises(RateLimitExceededError):
        login.check("fresh-address", email)
    login.check("fresh-address", "other@example.invalid")


@pytest.mark.parametrize("options", [
    "ssl_cert_reqs=none",
    "ssl_check_hostname=false",
    "ssl_check_hostname=&ssl_check_hostname=true",
    "ssl_cert_reqs=required&ssl_cert_reqs=none",
])
def test_production_redis_rejects_tls_downgrade(options: str) -> None:
    with pytest.raises(RuntimeError, match="certificate verification"):
        validate_production_redis_url(f"rediss://:synthetic@cache.invalid/0?{options}")


def test_production_redis_strict_url() -> None:
    validate_production_redis_url(
        "rediss://:synthetic@cache.invalid/0?ssl_cert_reqs=required&ssl_check_hostname=true"
    )
