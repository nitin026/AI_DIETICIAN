"""
routers/auth_router.py
User Authentication endpoints: Sign Up, Login, Logout, and User Info.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.deps import SESSION_COOKIE, extract_token_from_header, get_current_user
from backend.models.db_models import Profile, User
from backend.services import token_service
from backend.services.auth_service import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from backend.services.database import get_db
from backend.services.login_throttle import login_throttle

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _client_ip(request: Request) -> str | None:
    """
    Best-effort client address for throttling.

    `X-Forwarded-For` is only trusted when the deployment says it is behind a
    proxy, because a client can send that header itself — trusting it blindly
    would let an attacker rotate their own rate-limit bucket at will.
    """
    settings = get_settings()
    if getattr(settings, "trust_proxy_headers", False):
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _set_session_cookie(response: Response, token: str) -> None:
    """
    Store the session as an HttpOnly cookie.

    The browser client used to keep its token in `localStorage`, where any
    script running on the page — including anything injected through an XSS —
    could read it and take it away. A cookie marked HttpOnly is not readable
    from JavaScript at all.

    SameSite is strict because the frontend is served by this same application,
    so no legitimate cross-site request needs the cookie; that also removes the
    CSRF exposure that cookie auth would otherwise introduce. Secure follows
    the deployment: a cookie marked Secure is simply not sent over plain HTTP,
    which would break local development.
    """
    settings = get_settings()
    days = getattr(settings, "jwt_access_token_expire_days", 1)
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=days * 24 * 60 * 60,
        httponly=True,
        samesite="strict",
        secure=bool(getattr(settings, "cookie_secure", False)),
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE, path="/", samesite="strict")

EMAIL_REGEX = re.compile(r"^[\w\.\+\-]+@[\w\-]+(\.[\w\-]+)+$")


class SignUpRequest(BaseModel):
    email: str = Field(..., description="User email address")
    # bcrypt reads only the first 72 bytes; longer passwords were silently cut.
    password: str = Field(..., min_length=8, max_length=72, description="Password (8-72 characters)")
    name: str = Field(..., min_length=2, max_length=100, description="User full name")
    #: Itemised consent from the sign-up form, {purpose: granted}. Recorded
    #: with the privacy-notice version (services/consent_service.py).
    consents: Optional[dict[str, bool]] = None


class LoginRequest(BaseModel):
    email: str = Field(..., description="User email address")
    password: str = Field(..., description="User password")


class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    onboarding_completed: bool
    created_at: Optional[datetime] = None
    #: "patient" or "clinician". The frontend shows clinic tools only to
    #: clinicians; the server enforces it regardless (deps.require_clinician).
    role: str = "patient"


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    user: UserResponse


@router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def signup(
    payload: SignUpRequest, response: Response, request: Request, db: Session = Depends(get_db)
) -> AuthResponse:
    """Register a new user account with secure password hashing."""
    # Each signup costs a bcrypt hash and a row; scripts creating accounts in
    # bulk are limited per address (services/rate_limit.ACTION_LIMITS).
    from backend.services.rate_limit import client_key, enforce

    enforce("signup", f"ip:{client_key(request)}")
    email_clean = payload.email.strip().lower()
    name_clean = payload.name.strip()

    if not EMAIL_REGEX.match(email_clean):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Please provide a valid email address.",
        )

    if len(payload.password) < 8:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Password must be at least 8 characters long.",
        )

    # Check if email is already taken
    existing = db.execute(select(User).where(User.email == email_clean)).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists. Please log in.",
        )

    hashed = hash_password(payload.password)
    new_user = User(
        email=email_clean,
        name=name_clean,
        password_hash=hashed,
        is_active=True,
        onboarding_completed=False,
    )
    db.add(new_user)
    db.flush()

    # Ensure profile row exists
    profile = db.get(Profile, new_user.id)
    if not profile:
        profile = Profile(
            user_id=new_user.id,
            health_profile={"name": name_clean},
        )
        db.add(profile)

    db.commit()
    db.refresh(new_user)

    if payload.consents:
        from backend.services import consent_service

        try:
            consent_service.record(new_user.id, payload.consents)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    token = create_access_token({"sub": new_user.id, "email": new_user.email, "name": new_user.name})
    _set_session_cookie(response, token)

    return AuthResponse(
        access_token=token,
        user=UserResponse(
            id=new_user.id,
            email=new_user.email,
            name=new_user.name,
            onboarding_completed=new_user.onboarding_completed,
            role=new_user.role or "patient",
            created_at=new_user.created_at,
        ),
    )


@router.post("/login", response_model=AuthResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    """
    Authenticate with email and password.

    Rate limited per account and per client address. There was previously no
    limit at all, so passwords could be guessed against a known address as fast
    as the server would answer — and these accounts hold diagnoses and
    medication lists.
    """
    email_clean = payload.email.strip().lower()
    client_ip = _client_ip(request)

    # Checked before the password is verified: a locked-out caller must not
    # still cost a bcrypt hash per attempt.
    wait = login_throttle.retry_after(email_clean, client_ip)
    if wait:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                "Too many failed sign-in attempts. Please wait "
                + (f"{wait} seconds" if wait < 90 else f"{round(wait / 60)} minutes")
                + " and try again."
            ),
            headers={"Retry-After": str(wait)},
        )

    user = db.execute(select(User).where(User.email == email_clean)).scalar_one_or_none()

    if not user or not verify_password(payload.password, user.password_hash):
        login_throttle.record_failure(email_clean, client_ip)
        from backend.services import audit_service
        audit_service.record("auth.login_failed", subject_user_id=user.id if user else None, ip=client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password. Please check your credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated. Please contact support.",
        )

    login_throttle.record_success(email_clean, client_ip)
    from backend.services import audit_service
    audit_service.record("auth.login", actor_id=user.id, subject_user_id=user.id, ip=client_ip)
    token = create_access_token({"sub": user.id, "email": user.email, "name": user.name})
    _set_session_cookie(response, token)

    return AuthResponse(
        access_token=token,
        user=UserResponse(
            id=user.id,
            email=user.email,
            name=user.name,
            onboarding_completed=user.onboarding_completed,
            role=user.role or "patient",
            created_at=user.created_at,
        ),
    )


@router.get("/me", response_model=UserResponse)
async def get_current_user_profile(user: User = Depends(get_current_user)) -> UserResponse:
    """Return the profile info of the currently logged-in user."""
    return UserResponse(
        id=user.id,
        email=user.email,
        name=user.name,
        onboarding_completed=user.onboarding_completed,
        role=user.role or "patient",
        created_at=user.created_at,
    )


@router.post("/complete-onboarding", response_model=UserResponse)
async def complete_onboarding(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> UserResponse:
    """Mark onboarding as completed for the authenticated user."""
    user.onboarding_completed = True
    user.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    return UserResponse(
        id=user.id,
        email=user.email,
        name=user.name,
        onboarding_completed=user.onboarding_completed,
        role=user.role or "patient",
        created_at=user.created_at,
    )


@router.post("/logout")
async def logout(
    response: Response,
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_auth_token: str | None = Header(default=None, alias="X-Auth-Token"),
    session_cookie: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """
    End this session for real.

    This used to return "Logged out successfully." and do nothing: the token
    stayed valid for its full life, so a user logging out on a shared machine
    was told something that was not true. The token's `jti` now goes on the
    revocation list, every authenticated request checks that list, and the
    session cookie is cleared.

    Only the token this request was made with is revoked. Other devices stay
    signed in, which is what users expect from "log out".
    """
    token = extract_token_from_header(authorization, x_auth_token, session_cookie)
    payload = decode_access_token(token) if token else None
    if payload and payload.get("jti"):
        expires_at = datetime.fromtimestamp(
            int(payload.get("exp", 0)), tz=timezone.utc
        )
        token_service.revoke(db, payload["jti"], user.id, expires_at)
        # Cheap housekeeping on a rare endpoint, so the list cannot grow forever.
        token_service.purge_expired(db)

    _clear_session_cookie(response)
    return {"message": "Logged out. This session's token has been revoked."}
