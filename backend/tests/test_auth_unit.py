"""Unit tests for pure auth primitives, RBAC boundaries, rate limiter, and audit redaction."""

from __future__ import annotations

import uuid

import pytest
from argon2 import PasswordHasher, Type

from carpet_planner.audit.service import sanitize_audit_payload
from carpet_planner.auth.passwords import (
    hash_password,
    needs_rehash,
    verify_dummy_password,
    verify_password,
)
from carpet_planner.auth.rate_limiter import LoginRateLimiter, RateLimitExceededError
from carpet_planner.auth.rbac import (
    AuthorizationError,
    Permission,
    Principal,
    Role,
    authorize,
    has_permission,
)
from carpet_planner.auth.tokens import (
    derive_csrf_token,
    generate_session_token,
    hash_token,
    verify_csrf_token,
)


def test_argon2id_hashing_verification_and_rehash_detection() -> None:
    pw = "S3cureCarpet!Pass"
    hashed = hash_password(pw)
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, pw) is True
    assert verify_password(hashed, "wrong-password") is False
    assert verify_password("not-a-valid-hash", pw) is False
    assert needs_rehash(hashed) is False

    weak_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1, type=Type.ID)
    weak_hash = weak_hasher.hash(pw)
    assert needs_rehash(weak_hash) is True
    verify_dummy_password("anything")


def test_session_and_csrf_token_primitives() -> None:
    raw1 = generate_session_token()
    raw2 = generate_session_token()
    assert raw1 != raw2
    assert len(raw1) >= 32

    digest = hash_token(raw1)
    assert digest != raw1
    assert len(digest) == 64
    assert digest == hash_token(raw1)

    secret = b"test-csrf-hmac-secret-at-least-32b"
    csrf1 = derive_csrf_token(secret, digest)
    csrf2 = derive_csrf_token(secret, hash_token(raw2))
    assert verify_csrf_token(secret, digest, csrf1) is True
    assert verify_csrf_token(secret, digest, csrf2) is False
    assert verify_csrf_token(secret, digest, "") is False
    assert verify_csrf_token(secret, digest, None) is False


def test_rbac_separation_of_duties_and_least_privilege() -> None:
    assert has_permission(Role.PLANNER, Permission.PLANS_CREATE) is True
    assert has_permission(Role.PLANNER, Permission.PLANS_APPROVE) is False
    assert has_permission(Role.PLANNER, Permission.PLANS_ACTIVATE) is False

    assert has_permission(Role.PRODUCTION_MANAGER, Permission.PLANS_APPROVE) is True
    assert has_permission(Role.PRODUCTION_MANAGER, Permission.PLANS_ACTIVATE) is True
    assert has_permission(Role.PRODUCTION_MANAGER, Permission.PLANS_CREATE) is False

    for restricted_role in (Role.VIEWER, Role.OPERATOR, Role.MAINTENANCE, Role.WAREHOUSE):
        assert has_permission(restricted_role, Permission.PLANS_CREATE) is False
        assert has_permission(restricted_role, Permission.PLANS_APPROVE) is False
        assert has_permission(restricted_role, Permission.MACHINES_WRITE) is False
        assert has_permission(restricted_role, Permission.ORDERS_WRITE) is False
        assert has_permission(restricted_role, Permission.AUDIT_READ) is False


def test_authorize_denies_cross_company_and_unassigned_site() -> None:
    comp_a = uuid.uuid4()
    comp_b = uuid.uuid4()
    site_a1 = uuid.uuid4()
    site_a2 = uuid.uuid4()

    principal = Principal(
        user_id=uuid.uuid4(),
        company_id=comp_a,
        email="planner@a.example",
        full_name="Planner A",
        role=Role.PLANNER,
        allowed_site_ids=frozenset({site_a1}),
        session_token_hash="hash-123",
    )

    authorize(principal, Permission.MACHINES_READ, company_id=comp_a, site_id=site_a1)

    with pytest.raises(AuthorizationError) as exc_comp:
        authorize(principal, Permission.MACHINES_READ, company_id=comp_b, site_id=site_a1)
    assert exc_comp.value.code == "COMPANY_SCOPE_DENIED"

    with pytest.raises(AuthorizationError) as exc_site:
        authorize(principal, Permission.MACHINES_READ, company_id=comp_a, site_id=site_a2)
    assert exc_site.value.code == "SITE_SCOPE_DENIED"

    with pytest.raises(AuthorizationError) as exc_perm:
        authorize(principal, Permission.AUDIT_READ, company_id=comp_a)
    assert exc_perm.value.code == "PERMISSION_DENIED"


def test_login_rate_limiter_blocks_and_resets_after_window_or_success() -> None:
    now = 1000.0

    def fake_clock() -> float:
        return now

    limiter = LoginRateLimiter(
        max_attempts_per_identity=3,
        max_attempts_per_ip=5,
        window_seconds=60,
        clock=fake_clock,
    )

    for _ in range(3):
        limiter.check("10.0.0.1", "user@a.example")
        limiter.record_failure("10.0.0.1", "user@a.example")
        now += 1.0

    with pytest.raises(RateLimitExceededError) as exc_info:
        limiter.check("10.0.0.1", "user@a.example")
    assert exc_info.value.retry_after_seconds > 0

    # Other identity from same IP is still permitted under max_attempts_per_ip
    limiter.check("10.0.0.1", "other@a.example")

    # Advancing past window unblocks
    now += 61.0
    limiter.check("10.0.0.1", "user@a.example")

    # Successful login clears identity failures
    limiter.record_failure("10.0.0.2", "u2@a.example")
    limiter.record_failure("10.0.0.2", "u2@a.example")
    limiter.record_success("10.0.0.2", "u2@a.example")
    limiter.record_failure("10.0.0.2", "u2@a.example")
    limiter.check("10.0.0.2", "u2@a.example")


def test_audit_payload_redaction_nested_dicts_and_lists() -> None:
    sample = {
        "role": "planner",
        "password": "secret-password",
        "nested": {
            "password_hash": "$argon2id$...",
            "csrf_token": "abc",
            "api_key": "xyz",
            "safe_note": "ok",
        },
        "items": [
            {"authorization": "Bearer 123", "machine_code": "L01"},
            {"client_secret": "shh"},
        ],
    }
    redacted = sanitize_audit_payload(sample)
    assert redacted == {
        "role": "planner",
        "password": "[REDACTED]",
        "nested": {
            "password_hash": "[REDACTED]",
            "csrf_token": "[REDACTED]",
            "api_key": "[REDACTED]",
            "safe_note": "ok",
        },
        "items": [
            {"authorization": "[REDACTED]", "machine_code": "L01"},
            {"client_secret": "[REDACTED]"},
        ],
    }
    assert sanitize_audit_payload(None) is None
