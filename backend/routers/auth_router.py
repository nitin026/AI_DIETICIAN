"""
routers/auth_router.py
User Authentication endpoints: Sign Up, Login, Logout, and User Info.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.deps import get_current_user
from backend.models.db_models import Profile, User
from backend.services.auth_service import create_access_token, hash_password, verify_password
from backend.services.database import get_db

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

EMAIL_REGEX = re.compile(r"^[\w\.\+\-]+@[\w\-]+(\.[\w\-]+)+$")


class SignUpRequest(BaseModel):
    email: str = Field(..., description="User email address")
    password: str = Field(..., min_length=8, description="Password (at least 8 characters)")
    name: str = Field(..., min_length=2, max_length=100, description="User full name")


class LoginRequest(BaseModel):
    email: str = Field(..., description="User email address")
    password: str = Field(..., description="User password")


class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    onboarding_completed: bool
    created_at: Optional[datetime] = None


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    user: UserResponse


@router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def signup(payload: SignUpRequest, db: Session = Depends(get_db)) -> AuthResponse:
    """Register a new user account with secure password hashing."""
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

    token = create_access_token({"sub": new_user.id, "email": new_user.email, "name": new_user.name})

    return AuthResponse(
        access_token=token,
        user=UserResponse(
            id=new_user.id,
            email=new_user.email,
            name=new_user.name,
            onboarding_completed=new_user.onboarding_completed,
            created_at=new_user.created_at,
        ),
    )


@router.post("/login", response_model=AuthResponse)
async def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    """Authenticate user with email and password and return access token."""
    email_clean = payload.email.strip().lower()
    user = db.execute(select(User).where(User.email == email_clean)).scalar_one_or_none()

    if not user or not verify_password(payload.password, user.password_hash):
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

    token = create_access_token({"sub": user.id, "email": user.email, "name": user.name})

    return AuthResponse(
        access_token=token,
        user=UserResponse(
            id=user.id,
            email=user.email,
            name=user.name,
            onboarding_completed=user.onboarding_completed,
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
        created_at=user.created_at,
    )


@router.post("/logout")
async def logout(user: User = Depends(get_current_user)) -> dict[str, str]:
    """Client-side logout handler confirming session termination."""
    return {"message": "Logged out successfully."}
