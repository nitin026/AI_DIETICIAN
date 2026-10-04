"""
routers/demo_router.py
======================
Investor Demo Persona management endpoints.
Allows instant switching to complete, high-adherence clinical patient profiles
for pitch meetings, demonstrations, and clinical testing.
"""
from __future__ import annotations

import math
import uuid
from typing import Any, Optional
from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from backend.config import get_settings
from backend.services.demo_persona_service import activate_persona, list_personas, PERSONAS
from backend.services.auth_service import create_access_token
from backend.services.rate_limit import SlidingWindowLimiter, client_key

router = APIRouter()

#: Each activation seeds ~16 rows and needs no login, so it is rate-limited.
demo_limiter = SlidingWindowLimiter(max_events=5, window_seconds=60 * 60)

ID_ALIASES: dict[str, str] = {
    "rahul": "metabolic_reversal",
    "ananya": "vegan_athlete",
    "sunita": "healthy_aging",
}


class ActivatePersonaRequest(BaseModel):
    persona_id: Optional[str] = Field(default=None, description="ID of persona: metabolic_reversal, vegan_athlete, healthy_aging")
    persona_key: Optional[str] = Field(default=None, description="Alias or key of persona: rahul, ananya, sunita")

    # SECURITY: `user_id` used to be accepted here and passed straight through to
    # create_access_token as the token subject. That made this unauthenticated
    # endpoint an account-takeover primitive: POST {"user_id": "<any-uuid>"}
    # returned a valid 14-day JWT for that account. A persona may now only ever
    # seed and mint a token for its own fixed demo id.


@router.get("/personas")
async def get_personas() -> dict[str, Any]:
    """List available investor demo personas."""
    return {"personas": list_personas()}


def _create_demo_account(user_id: str, name: str) -> None:
    """
    A real (password-less, unusable-to-log-in) account row, so the demo token
    passes the same account checks as everyone else's.
    """
    import secrets

    from backend.models.db_models import User
    from backend.services.auth_service import hash_password
    from backend.services.database import SessionLocal

    with SessionLocal() as db:
        db.add(User(id=user_id, email=f"{user_id}@demo.invalid", name=name,
                    password_hash=hash_password(secrets.token_urlsafe(32)),
                    onboarding_completed=True))
        db.commit()


@router.get("/status")
async def demo_status() -> dict[str, bool]:
    """Whether demo personas are offered here; the frontend hides the button when not."""
    return {"enabled": bool(get_settings().enable_demo_personas)}


@router.post("/activate")
async def activate_persona_endpoint(
    request: ActivatePersonaRequest, http_request: Request
) -> dict[str, Any]:
    """Activate a demo persona with full profile, 14 days of adherence logs, and meal plan."""
    if not get_settings().enable_demo_personas:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo personas are disabled on this deployment.",
        )
    wait = demo_limiter.hit(client_key(http_request))
    if wait:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many demo sessions from this address. Try again later.",
            headers={"Retry-After": str(math.ceil(wait))},
        )

    raw_key = request.persona_key or request.persona_id or "metabolic_reversal"
    resolved_id = ID_ALIASES.get(raw_key.lower(), raw_key)
    if resolved_id not in PERSONAS:
        resolved_id = "metabolic_reversal"

    # Every activation gets its own throwaway account. All callers used to share
    # the persona's fixed id, so one visitor's chat was the next visitor's
    # history, and every call appended another 14 logs to the same account.
    # The id is still server-chosen: no caller-supplied target (see above).
    session_user_id = f"demo-{resolved_id}-{uuid.uuid4().hex[:12]}"
    _create_demo_account(session_user_id, PERSONAS[resolved_id]["name"])
    result = activate_persona(resolved_id, target_user_id=session_user_id)
    persona = PERSONAS[resolved_id]
    active_uid = result["user_id"]

    token = create_access_token(data={"sub": active_uid, "email": persona["email"]})

    return {
        "status": "success",
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": active_uid,
            "name": persona["name"],
            "email": persona["email"],
            "onboarding_completed": True,
            "health_profile": persona["health_profile"],
            "preference_profile": persona["preference_profile"],
        },
        "persona": {
            "id": persona["id"],
            "name": persona["name"],
            "headline": persona["tagline"],
        },
        "data": result,
    }
