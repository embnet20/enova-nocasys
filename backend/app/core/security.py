"""هش و بررسی رمز عبور کارمندان (PBKDF2-HMAC-SHA256، بدون وابستگی اضافی)."""
from __future__ import annotations

import hashlib
import hmac
import secrets

_ITERATIONS = 150_000
_PREFIX = "pbkdf2_sha256"


def hash_password(raw: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", raw.encode("utf-8"), bytes.fromhex(salt), _ITERATIONS)
    return f"{_PREFIX}${_ITERATIONS}${salt}${digest.hex()}"


def verify_password(raw: str, stored: str) -> bool:
    try:
        prefix, iterations, salt, digest = (stored or "").split("$")
        if prefix != _PREFIX:
            return False
        computed = hashlib.pbkdf2_hmac(
            "sha256", raw.encode("utf-8"), bytes.fromhex(salt), int(iterations)
        )
        return hmac.compare_digest(computed.hex(), digest)
    except (ValueError, TypeError):
        return False
