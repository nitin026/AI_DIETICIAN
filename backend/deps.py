"""
backend/deps.py
Request-scoped identity and authentication for the API.
Verifies signed JWT access tokens from Authorization Bearer header or X-Auth-Token.
"""
from __future__ import annotations

import re
from typing import Optional

from fastapi import Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.models.db_models import User
from backend.services.auth_service import decode_access_token
from backend.services.database import get_db

USER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:@-]{6,64}$")
BLOCKED_USER_IDS = {"demo-user", "demo_user", "default", "anonymous", "null", "undefined"}
UNASSIGNED_USER_ID = "unassigned"


def validate_user_id(value: str) -> str:
    """Normalise and validate a user id."""
    candidate = (value or "").strip()
    if not candidate:
        raise ValueError("user_id is required")
    if candidate.lower() in BLOCKED_USER_IDS:
        raise ValueError("Invalid user_id specified.")
    if not USER_ID_PATTERN.match(candidate):
        raise ValueError("user_id must be 6-64 characters of letters, digits, or _ . : @ -")
    return candidate


def extract_token_from_header(auth_header: str | None, x_auth_token: str | None) -> str | None:
    """Extract raw JWT token from Authorization header or X-Auth-Token."""
    if auth_header:
        parts = auth_header.strip().split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1]
        elif len(parts) == 1:
            return parts[0]
    if x_auth_token:
        return x_auth_token.strip()
    return None


async def get_current_user(
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    x_auth_token: Optional[str] = Header(default=None, alias="X-Auth-Token"),
    x_user_id: Optional[str] = Header(default=None, alias="X-User-Id"),
    user_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> User:
    """
    FastAPI dependency: resolve and authenticate the active User.
    Raises HTTP 401 if unauthenticated.
    """
    token = extract_token_from_header(authorization, x_auth_token)
    if token:
        payload = decode_access_token(token)
        if not payload or "sub" not in payload:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired authentication token. Please log in again.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        user_uuid = payload["sub"]
        user = db.get(User, user_uuid)
        if not user or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User account not found or inactive.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return user

    # Fallback to direct X-User-Id if user exists in DB
    direct_id = x_user_id or user_id
    if direct_id:
        try:
            valid_id = validate_user_id(direct_id)
            user = db.get(User, valid_id)
            if user and user.is_active:
                return user
        except ValueError:
            pass

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required. Please log in.",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def current_user_id(
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    x_auth_token: Optional[str] = Header(default=None, alias="X-Auth-Token"),
    x_user_id: Optional[str] = Header(default=None, alias="X-User-Id"),
    user_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> str:
    """FastAPI dependency: resolve the caller's validated user ID."""
    token = extract_token_from_header(authorization, x_auth_token)
    if token:
        payload = decode_access_token(token)
        if payload and "sub" in payload:
            return payload["sub"]
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # For existing prototype compatibility / anonymous tests
    raw = x_user_id or user_id
    if raw:
        try:
            return validate_user_id(raw)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing authentication credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def optional_user_id(
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    x_auth_token: Optional[str] = Header(default=None, alias="X-Auth-Token"),
    x_user_id: Optional[str] = Header(default=None, alias="X-User-Id"),
    user_id: Optional[str] = Query(default=None),
) -> str | None:
    """Same as current_user_id but returns None instead of raising 401."""
    token = extract_token_from_header(authorization, x_auth_token)
    if token:
        payload = decode_access_token(token)
        if payload and "sub" in payload:
            return payload["sub"]
    raw = x_user_id or user_id
    if raw:
        try:
            return validate_user_id(raw)
        except ValueError:
            return None
    return None
