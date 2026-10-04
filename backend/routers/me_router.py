"""
routers/me_router.py

A person's rights over their own data (Digital Personal Data Protection Act
2023, ss. 6 and 11-13): see and change consents, get a copy of everything,
erase the account, change the password. None of this existed: there was no
export, no deletion and no password change, and chat history was kept
forever.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from backend.deps import current_user_id
from backend.models.db_models import (
    AdherenceLog, CareTeam, ChatMessage, ClinicMembership, CommunicationMessage, Consent,
    MealFeedback, Observation, Profile, Reminder, User,
)
from backend.services import audit_service, care_team, consent_service, messaging, observation_service
from backend.services.auth_service import hash_password, verify_password
from backend.services.database import get_db
from backend.services.rate_limit import client_key, enforce
from backend.services.storage_service import storage

router = APIRouter(dependencies=[Depends(current_user_id)])

#: Every table holding a person's rows, and its user column. Deletion walks
#: this list explicitly (the older tables have no foreign keys).
_OWNED: list[tuple[Any, Any]] = [
    (Profile, Profile.user_id), (ChatMessage, ChatMessage.user_id),
    (MealFeedback, MealFeedback.user_id), (AdherenceLog, AdherenceLog.user_id),
    (Reminder, Reminder.user_id), (CommunicationMessage, CommunicationMessage.user_id),
    (Observation, Observation.user_id), (Consent, Consent.user_id),
    (ClinicMembership, ClinicMembership.user_id),
]


# ── Consent ─────────────────────────────────────────────────────────────────

@router.get("/consents")
async def get_consents(user_id: str = Depends(current_user_id)) -> dict:
    return consent_service.purposes_view(user_id)


class ConsentUpdate(BaseModel):
    decisions: dict[str, bool] = Field(min_length=1)


@router.put("/consents")
async def put_consents(update: ConsentUpdate, request: Request,
                       user_id: str = Depends(current_user_id)) -> dict:
    if update.decisions.get("core_service") is False:
        raise HTTPException(
            status_code=409,
            detail="The service cannot run without storing your data. To stop, delete your account instead.",
        )
    try:
        consent_service.record(user_id, update.decisions)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    audit_service.record("consent.update", actor_id=user_id, subject_user_id=user_id,
                         detail={k: bool(v) for k, v in update.decisions.items()}, ip=client_key(request))
    return consent_service.purposes_view(user_id)


# ── Export ──────────────────────────────────────────────────────────────────

@router.get("/export")
async def export_my_data(request: Request, user_id: str = Depends(current_user_id),
                         db: Session = Depends(get_db)) -> dict:
    """Everything held about the caller, as JSON (right of access, DPDP s.11)."""
    user = db.get(User, user_id)
    collections = {
        name: storage.list_records(name, user_id, limit=None)
        for name in ("chat_messages", "meal_feedback", "adherence_logs", "reminders", "communication_messages")
    }
    observations = [
        observation_service.as_fhir(observation_service.to_view(o), f"Patient/{user_id}")
        for o in db.execute(select(Observation).where(Observation.user_id == user_id)).scalars()
    ]
    audit_service.record("data.export", actor_id=user_id, subject_user_id=user_id, ip=client_key(request))
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "format": "AI Dietitian export v1 (observations follow FHIR R4 Observation fields)",
        "account": {"id": user.id, "email": user.email, "name": user.name, "role": user.role,
                    "created_at": user.created_at.isoformat() if user.created_at else None},
        "profile": storage.get_profile(user_id),
        "consents": consent_service.current(user_id),
        "care_team": care_team.team_of(user_id),
        "observations": observations,
        **collections,
        "audit_events": audit_service.events_for(user_id),
    }


# ── Deletion ────────────────────────────────────────────────────────────────

class DeleteRequest(BaseModel):
    confirm: str = Field(description='Type "DELETE" to confirm.')
    password: str = Field(min_length=1)


@router.delete("")
async def delete_my_account(body: DeleteRequest, request: Request,
                            user_id: str = Depends(current_user_id),
                            db: Session = Depends(get_db)) -> dict:
    """Erase the account and every row that belongs to it (right of erasure, DPDP s.12)."""
    if body.confirm != "DELETE":
        raise HTTPException(status_code=422, detail='Type "DELETE" to confirm.')
    user = db.get(User, user_id)
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=403, detail="Password is incorrect.")
    removed: dict[str, int] = {}
    for model, column in _OWNED:
        removed[model.__tablename__] = db.execute(delete(model).where(column == user_id)).rowcount
    removed["care_team"] = db.execute(delete(CareTeam).where(
        or_(CareTeam.patient_id == user_id, CareTeam.clinician_id == user_id))).rowcount
    db.delete(user)
    db.commit()
    # The audit record keeps the fact of deletion and counts, not the data.
    audit_service.record("account.delete", actor_id=user_id, subject_user_id=user_id,
                         detail={"rows_removed": removed}, ip=client_key(request))
    return {"deleted": True, "rows_removed": removed}


# ── Password ────────────────────────────────────────────────────────────────

class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=8, max_length=72)


@router.post("/password")
async def change_password(body: PasswordChange, request: Request,
                          user_id: str = Depends(current_user_id),
                          db: Session = Depends(get_db)) -> dict:
    user = db.get(User, user_id)
    if user is None or not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=403, detail="Current password is incorrect.")
    user.password_hash = hash_password(body.new_password)
    # Every existing session, on every device, stops working.
    user.sessions_valid_after = datetime.now(timezone.utc)
    db.commit()
    audit_service.record("auth.password_change", actor_id=user_id, subject_user_id=user_id,
                         ip=client_key(request))
    return {"changed": True, "signed_out_everywhere": True}



# ── Phone for reminders ─────────────────────────────────────────────────────

class PhoneStart(BaseModel):
    phone: str = Field(min_length=10, max_length=20)
    channel: Literal["sms", "whatsapp"] = "sms"


class PhoneCode(BaseModel):
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


@router.get("/phone")
async def get_phone(user_id: str = Depends(current_user_id)) -> dict:
    return messaging.phone_view(user_id)


@router.post("/phone")
async def start_phone_verification(body: PhoneStart, request: Request,
                                   user_id: str = Depends(current_user_id)) -> dict:
    enforce("otp", f"user:{user_id}")
    try:
        result = messaging.start_verification(user_id, body.phone, body.channel)
    except messaging.MessagingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit_service.record("phone.verification_sent", actor_id=user_id, subject_user_id=user_id,
                         ip=client_key(request))
    return result


@router.post("/phone/verify")
async def confirm_phone(body: PhoneCode, request: Request, user_id: str = Depends(current_user_id)) -> dict:
    try:
        result = messaging.confirm_verification(user_id, body.code)
    except messaging.MessagingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit_service.record("phone.verified", actor_id=user_id, subject_user_id=user_id, ip=client_key(request))
    return result


@router.delete("/phone")
async def delete_phone(request: Request, user_id: str = Depends(current_user_id)) -> dict:
    messaging.remove_phone(user_id)
    audit_service.record("phone.removed", actor_id=user_id, subject_user_id=user_id, ip=client_key(request))
    return {"removed": True}
