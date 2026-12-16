"""Cryptographic session token and HMAC CSRF token helpers."""

from __future__ import annotations

import hashlib
import hmac
import secrets


def generate_session_token() -> str:
    """Generate a high-entropy URL-safe session token."""
    return secrets.token_urlsafe(32)


def hash_token(raw_token: str) -> str:
    """Hash a session token with SHA-256 before persistence or lookup."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def derive_csrf_token(secret: bytes, session_token_hash: str) -> str:
    """Derive a per-session CSRF token via HMAC-SHA256."""
    return hmac.new(
        secret,
        session_token_hash.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_csrf_token(
    secret: bytes,
    session_token_hash: str,
    provided_token: str | None,
) -> bool:
    """Verify a submitted CSRF token against the session's derived HMAC in constant time."""
    if not provided_token:
        return False
    expected = derive_csrf_token(secret, session_token_hash)
    return hmac.compare_digest(expected, provided_token)
