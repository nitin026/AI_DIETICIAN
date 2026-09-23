"""
services/auth_service.py
Authentication, password hashing, and JWT token management.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from uuid import uuid4
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from loguru import logger

from backend.config import get_settings

try:
    import bcrypt
    _HAS_BCRYPT = True
except ImportError:
    _HAS_BCRYPT = False

try:
    import jwt
    _HAS_PYJWT = True
except ImportError:
    _HAS_PYJWT = False


def hash_password(password: str) -> str:
    """Hash password securely using bcrypt or PBKDF2-HMAC-SHA256 fallback."""
    if not password:
        raise ValueError("Password cannot be empty.")
    if _HAS_BCRYPT:
        salt = bcrypt.gensalt(rounds=12)
        hashed = bcrypt.hashpw(password.encode("utf-8"), salt)
        return "bcrypt$" + hashed.decode("utf-8")
    
    # Fallback to standard library PBKDF2-HMAC-SHA256
    salt = secrets.token_hex(16)
    iterations = 200_000
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${dk.hex()}"


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify plain password against hashed password."""
    if not plain_password or not hashed_password:
        return False
    try:
        if hashed_password.startswith("bcrypt$"):
            if not _HAS_BCRYPT:
                logger.error("Bcrypt is not installed to verify this password hash.")
                return False
            raw_hash = hashed_password[len("bcrypt$"):].encode("utf-8")
            return bcrypt.checkpw(plain_password.encode("utf-8"), raw_hash)
        elif hashed_password.startswith("pbkdf2_sha256$"):
            parts = hashed_password.split("$")
            if len(parts) != 4:
                return False
            _, iters_str, salt, expected_hex = parts
            iterations = int(iters_str)
            dk = hashlib.pbkdf2_hmac("sha256", plain_password.encode("utf-8"), salt.encode("utf-8"), iterations)
            return secrets.compare_digest(dk.hex(), expected_hex)
        elif hashed_password.startswith("$2b$") or hashed_password.startswith("$2a$"):
            # Direct bcrypt string without prefix
            if _HAS_BCRYPT:
                return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
        return False
    except Exception as exc:
        logger.warning("Error verifying password: {}", exc)
        return False


def create_access_token(data: dict[str, Any], expires_delta: timedelta | None = None) -> str:
    """
    Generate a signed JWT carrying a unique `jti`.

    The `jti` is what makes logout possible: see services/token_service.
    """
    settings = get_settings()
    secret = settings.jwt_secret_key or os.environ.get("JWT_SECRET_KEY", "default-secret-key-1234")
    algorithm = getattr(settings, "jwt_algorithm", "HS256")
    days = getattr(settings, "jwt_access_token_expire_days", 14)

    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(days=days))
    to_encode.update({
        "exp": int(expire.timestamp()),
        "iat": int(datetime.now(timezone.utc).timestamp()),
        # A unique id per token, so that logging out can name *this* token.
        # Without it revocation is impossible and /api/auth/logout can only
        # report an outcome it did not produce.
        "jti": to_encode.get("jti") or uuid4().hex,
    })

    if _HAS_PYJWT:
        return jwt.encode(to_encode, secret, algorithm=algorithm)

    # Fallback to pure-Python HMAC-SHA256 JWT
    def b64url(b: bytes) -> str:
        return base64.urlsafe_b64encode(b).decode("utf-8").rstrip("=")

    header = {"alg": "HS256", "typ": "JWT"}
    hdr_b64 = b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = b64url(json.dumps(to_encode, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{hdr_b64}.{payload_b64}".encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    sig_b64 = b64url(sig)
    return f"{hdr_b64}.{payload_b64}.{sig_b64}"


def decode_access_token(token: str) -> dict[str, Any] | None:
    """Decode and validate a JWT token, returning payload dict or None if invalid/expired."""
    if not token:
        return None
    settings = get_settings()
    secret = settings.jwt_secret_key or os.environ.get("JWT_SECRET_KEY", "default-secret-key-1234")
    algorithm = getattr(settings, "jwt_algorithm", "HS256")

    if _HAS_PYJWT:
        try:
            return jwt.decode(token, secret, algorithms=[algorithm])
        except Exception:
            return None

    # Fallback decoder
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        hdr_b64, payload_b64, sig_b64 = parts
        signing_input = f"{hdr_b64}.{payload_b64}".encode("utf-8")
        expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
        
        # Base64 decode signature
        padding = "=" * (4 - len(sig_b64) % 4) if len(sig_b64) % 4 else ""
        actual_sig = base64.urlsafe_b64decode(sig_b64 + padding)
        if not secrets.compare_digest(expected_sig, actual_sig):
            return None

        # Base64 decode payload
        payload_padding = "=" * (4 - len(payload_b64) % 4) if len(payload_b64) % 4 else ""
        payload_json = base64.urlsafe_b64decode(payload_b64 + payload_padding).decode("utf-8")
        payload = json.loads(payload_json)

        exp = payload.get("exp")
        if exp and datetime.now(timezone.utc).timestamp() > exp:
            return None
        return payload
    except Exception as exc:
        logger.debug("Failed to decode token: {}", exc)
        return None
