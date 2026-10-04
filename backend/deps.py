"""
backend/deps.py
Request-scoped identity, authentication and authorization for the API.

Authentication is by signed JWT only, supplied as `Authorization: Bearer <token>`,
`X-Auth-Token`, or the `ai_dietitian_session` cookie that the browser client
uses. The cookie is `HttpOnly`, so script running in the page cannot read it.

A token is accepted only if its signature is valid, it has not expired, and its
`jti` is not on the revocation list — logging out puts it there, which is what
makes `POST /api/auth/logout` mean something.

SECURITY NOTE
-------------
This module used to accept an unsigned `X-User-Id` header (or `?user_id=`) as a
fallback credential. Anything the client can type is not a credential: it let any
caller read and write any other user's clinical data simply by naming them. That
fallback has been removed. `validate_user_id` remains, but it is *input
validation* for ids carried in request bodies — never proof of identity.

Authorization is separate from authentication. Handlers that accept a `user_id`
in the path or body must pass it through `assert_can_access` so a request cannot
act on behalf of somebody else.
"""
from __future__ import annotations

import re
from typing import Optional

from fastapi import Cookie, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from backend.models.db_models import User
from backend.services.auth_service import decode_access_token
from backend.services.database import get_db
from backend.services.token_service import is_revoked

#: Name of the HttpOnly session cookie the browser client authenticates with.
SESSION_COOKIE = "ai_dietitian_session"

USER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:@-]{6,64}$")
BLOCKED_USER_IDS = {
    "demo-user",
    "demo_user",
    "default",
    "anonymous",
    "null",
    "undefined",
    "guest-user",
}
UNASSIGNED_USER_ID = "unassigned"

#: Roles permitted to read data across patients (clinic dashboard, observability).
CLINICIAN_ROLES = frozenset({"clinician", "admin"})

_UNAUTHENTICATED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Authentication required. Please log in.",
    headers={"WWW-Authenticate": "Bearer"},
)
_INVALID_TOKEN = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Invalid or expired authentication token. Please log in again.",
    headers={"WWW-Authenticate": "Bearer"},
)
_REVOKED_TOKEN = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="This session has been logged out. Please log in again.",
    headers={"WWW-Authenticate": "Bearer"},
)


def validate_user_id(value: str) -> str:
    """
    Normalise and validate a user id carried in a request body.

    This is a *shape* check only. It says nothing about whether the caller is
    allowed to act for that id — see `assert_can_access`.
    """
    candidate = (value or "").strip()
    if not candidate:
        raise ValueError("user_id is required")
    if candidate.lower() in BLOCKED_USER_IDS:
        raise ValueError("Invalid user_id specified.")
    if not USER_ID_PATTERN.match(candidate):
        raise ValueError("user_id must be 6-64 characters of letters, digits, or _ . : @ -")
    return candidate


def extract_token_from_header(
    auth_header: str | None,
    x_auth_token: str | None,
    session_cookie: str | None = None,
) -> str | None:
    """
    Extract a raw JWT from a header or the session cookie.

    Headers are checked first so an API client's explicit credential always
    wins over whatever cookie the browser happened to send.
    """
    if auth_header:
        parts = auth_header.strip().split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1]
        if len(parts) == 1:
            return parts[0]
    if x_auth_token:
        return x_auth_token.strip()
    if session_cookie:
        return session_cookie.strip()
    return None


def _issued_before_cutoff(user: User, payload: dict) -> bool:
    """True when the token predates the account's sign-out-everywhere instant."""
    cutoff = user.sessions_valid_after
    if cutoff is None:
        return False
    if cutoff.tzinfo is None:
        from datetime import timezone as _tz
        cutoff = cutoff.replace(tzinfo=_tz.utc)
    issued = payload.get("iat")
    return issued is None or int(issued) < int(cutoff.timestamp())


async def get_current_user(
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    x_auth_token: Optional[str] = Header(default=None, alias="X-Auth-Token"),
    session_cookie: Optional[str] = Cookie(default=None, alias=SESSION_COOKIE),
    db: Session = Depends(get_db),
) -> User:
    """
    FastAPI dependency: resolve and authenticate the active User from a JWT.

    Raises 401 when there is no token, the token is invalid, expired or revoked,
    or the subject no longer maps to an active account.
    """
    token = extract_token_from_header(authorization, x_auth_token, session_cookie)
    if not token:
        raise _UNAUTHENTICATED

    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        raise _INVALID_TOKEN
    if is_revoked(db, payload.get("jti")):
        raise _REVOKED_TOKEN

    user = db.get(User, payload["sub"])
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found or inactive.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if _issued_before_cutoff(user, payload):
        raise _REVOKED_TOKEN
    return user


async def current_user_id(
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    x_auth_token: Optional[str] = Header(default=None, alias="X-Auth-Token"),
    session_cookie: Optional[str] = Cookie(default=None, alias=SESSION_COOKIE),
    db: Session = Depends(get_db),
) -> str:
    """
    FastAPI dependency: the authenticated caller's user id.

    Lighter than `get_current_user` — it does not load the account record — but
    it does check the revocation list, because a logged-out token must not be
    able to reach *any* endpoint. Use `get_current_user` when you need the
    account itself or its role.
    """
    token = extract_token_from_header(authorization, x_auth_token, session_cookie)
    if not token:
        raise _UNAUTHENTICATED

    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        raise _INVALID_TOKEN
    if is_revoked(db, payload.get("jti")):
        raise _REVOKED_TOKEN
    # The token alone used to be enough: a deactivated or deleted account, or
    # a token from before a password change, kept full access until expiry.
    user = db.get(User, str(payload["sub"]))
    if user is None or not user.is_active:
        raise _INVALID_TOKEN
    if _issued_before_cutoff(user, payload):
        raise _REVOKED_TOKEN
    return str(payload["sub"])


def require_consent(purpose: str):
    """
    Dependency factory: refuse when the caller has refused or withdrawn
    consent for `purpose` (DPDP Act 2023 s.6). Accounts that were never asked
    pass until they answer; see services/consent_service.has.
    """
    async def dependency(user_id: str = Depends(current_user_id)) -> str:
        from backend.services import consent_service

        if not consent_service.has(user_id, purpose):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "consent_required", "purpose": purpose,
                        "message": "This feature uses AI providers, which you have switched off "
                                   "in your privacy settings."},
            )
        return user_id

    return dependency


async def require_clinician(user: User = Depends(get_current_user)) -> User:
    """
    FastAPI dependency for endpoints that read across patients.

    The clinic dashboard and the observability snapshot expose every patient's
    risk level, adherence and message history. Those are not patient-facing
    views, so authenticating is not enough — the account must hold a clinician
    role.
    """
    role = (user.role or "patient").lower()
    if role not in CLINICIAN_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This view is restricted to clinician accounts.",
        )
    # The role alone is not enough: a clinician's registration must have been
    # checked by an admin first (Telemedicine Practice Guidelines 2020).
    # Which patients they then see is decided by services/care_team.py.
    if role == "clinician" and not user.registration_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your clinician registration has not been verified yet.",
        )
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    """Platform administration: verifying clinician registrations."""
    if (user.role or "patient").lower() != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="This action is restricted to administrators.")
    return user


def assert_can_access(requested_user_id: str | None, authenticated_user_id: str) -> str:
    """
    Authorize a request that names a `user_id` in its path or body.

    Returns the id to operate on. A missing id defaults to the caller's own; a
    mismatched one is a 403 rather than a 404, because the resource does exist —
    this caller simply may not touch it.
    """
    if not requested_user_id:
        return authenticated_user_id
    if str(requested_user_id) != str(authenticated_user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not allowed to access another user's data.",
        )
    return authenticated_user_id
