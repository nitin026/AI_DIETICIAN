"""
routers/demo_router.py
======================
Investor Demo Persona management endpoints.
Allows instant switching to complete, high-adherence clinical patient profiles
for pitch meetings, demonstrations, and clinical testing.
"""
from __future__ import annotations

from typing import Any, Optional
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from backend.config import get_settings
from backend.services.demo_persona_service import activate_persona, list_personas, PERSONAS
from backend.services.auth_service import create_access_token

router = APIRouter()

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


@router.post("/activate")
async def activate_persona_endpoint(request: ActivatePersonaRequest) -> dict[str, Any]:
    """Activate a demo persona with full profile, 14 days of adherence logs, and meal plan."""
    if not get_settings().enable_demo_personas:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo personas are disabled on this deployment.",
        )

    raw_key = request.persona_key or request.persona_id or "metabolic_reversal"
    resolved_id = ID_ALIASES.get(raw_key.lower(), raw_key)
    if resolved_id not in PERSONAS:
        resolved_id = "metabolic_reversal"

    # No caller-supplied target: the persona seeds only its own fixed demo id.
    result = activate_persona(resolved_id)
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
