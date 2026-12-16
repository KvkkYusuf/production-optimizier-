"""Argon2id password hashing and constant-time verification helpers."""

from __future__ import annotations

import secrets

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_HASHER = PasswordHasher(type=Type.ID)
_DUMMY_HASH = _HASHER.hash(secrets.token_urlsafe(24))


def hash_password(plain: str) -> str:
    """Hash a plaintext password using Argon2id with library defaults."""
    return _HASHER.hash(plain)


def verify_password(password_hash: str, plain: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    if not password_hash or not plain:
        return False
    try:
        return _HASHER.verify(password_hash, plain)
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """Return True when an existing hash uses outdated Argon2id parameters."""
    try:
        return _HASHER.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def verify_dummy_password(plain: str) -> None:
    """Run Argon2id verification against a dummy hash for unknown-user timing parity."""
    verify_password(_DUMMY_HASH, plain or "dummy-timing-probe")
