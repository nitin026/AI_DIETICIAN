"""
routers/care_router.py

"Ask a dietitian": a person can ask for a human at any point, and every
safety-gate referral offers the same. The request appears on the clinic
dashboard as an item needing clinician review.

Every Indian programme with published outcomes (Fitterfly, Twin Health,
Wellthy) puts a clinician or coach in the loop; the Telemedicine Practice
Guidelines 2020 also leave counselling and prescribing to a registered
practitioner, not to software.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field

from backend.deps import current_user_id
from backend.services import audit_service, care_team, red_flags
from backend.services.rate_limit import client_key
from backend.services.storage_service import storage

router = APIRouter(dependencies=[Depends(current_user_id)])


class CareRequest(BaseModel):
    reason: Literal["question", "plan_review", "safety_referral", "lab_results", "other"] = "question"
    message: str = Field(default="", max_length=1000)
    preferred_contact: Literal["in_app", "call", "whatsapp"] = "in_app"


@router.post("/request")
async def request_dietitian(request: CareRequest, user_id: str = Depends(current_user_id)) -> dict:
    flag = red_flags.screen(request.message) if request.message else None
    risk = "high" if flag is not None or request.reason == "safety_referral" else "medium"
    saved = storage.append("communication_messages", {
        "user_id": user_id,
        "channel": "in_app",
        "direction": "inbound",
        "message_type": "freeform",
        "content": request.message or f"Patient asked for a dietitian ({request.reason}).",
        "status": "awaiting_clinician",
        "provider": "in_app",
        "intent": f"dietitian_request:{request.reason}",
        "risk_level": risk,
        "metadata": {"preferred_contact": request.preferred_contact, "requires_human_review": True},
    })
    reply = (
        "Your request has been sent to the clinic team. A dietitian will review it"
        + (" and contact you" if request.preferred_contact != "in_app" else "")
        + ". If this is urgent, call 112 or 108."
    )
    return {"status": "requested", "request_id": saved.get("id"), "risk_level": risk,
            "message": flag.message if flag else reply}


# ── My care team ────────────────────────────────────────────────────────────
# Patient-initiated: the patient names a verified clinician by email. The link
# needs explicit consent to clinician sharing and stops working the moment
# that consent is withdrawn (services/care_team.py).

class TeamLink(BaseModel):
    clinician_email: EmailStr


@router.get("/team")
async def my_team(user_id: str = Depends(current_user_id)) -> dict:
    return {"sharing_consent": care_team.sharing_granted(user_id), "members": care_team.team_of(user_id)}


@router.post("/team")
async def add_to_team(link: TeamLink, request: Request, user_id: str = Depends(current_user_id)) -> dict:
    try:
        member = care_team.link(user_id, str(link.clinician_email))
    except care_team.CareTeamError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit_service.record("care_team.link", actor_id=user_id, subject_user_id=user_id,
                         detail={"clinician_id": member["clinician_id"]}, ip=client_key(request))
    return member


@router.delete("/team/{clinician_id}")
async def remove_from_team(clinician_id: str, request: Request,
                           user_id: str = Depends(current_user_id)) -> dict:
    if not care_team.unlink(user_id, clinician_id):
        raise HTTPException(status_code=404, detail="That clinician is not on your care team.")
    audit_service.record("care_team.unlink", actor_id=user_id, subject_user_id=user_id,
                         detail={"clinician_id": clinician_id}, ip=client_key(request))
    return {"removed": True}
