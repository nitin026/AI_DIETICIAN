"""
routers/clinician_router.py

Clinician registration and its verification.

Any account could be given the clinician role and so read patient records,
with nothing recording who the practitioner was. Now a doctor or dietitian
applies with their registration (National Medical Commission / State Medical
Council number, or a dietitian credential such as the Indian Dietetic
Association's RD), and the role is granted only when an admin has checked it
against the council's register. Telemedicine Practice Guidelines 2020
require a registered medical practitioner for any consultation.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.deps import get_current_user, require_admin
from backend.models.db_models import User
from backend.services import audit_service
from backend.services.database import get_db
from backend.services.rate_limit import client_key

router = APIRouter()


class ClinicianApplication(BaseModel):
    profession: Literal["doctor", "dietitian"]
    registration_number: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9/._ -]+$")
    #: e.g. "National Medical Commission", "Maharashtra Medical Council",
    #: "Indian Dietetic Association (RD)".
    registration_council: str = Field(min_length=2, max_length=80)


def _status(user: User) -> dict:
    if (user.role or "").lower() == "clinician" and user.registration_verified:
        state = "verified"
    elif user.registration_number:
        state = "pending"
    else:
        state = "none"
    return {"status": state, "registration_number": user.registration_number,
            "registration_council": user.registration_council}


@router.get("/me")
async def my_application(user: User = Depends(get_current_user)) -> dict:
    return _status(user)


@router.post("/apply")
async def apply(application: ClinicianApplication, request: Request,
                user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    if (user.role or "").lower() == "admin":
        raise HTTPException(status_code=409, detail="Administrator accounts cannot apply.")
    record = db.get(User, user.id)
    record.registration_number = application.registration_number.strip()
    record.registration_council = f"{application.registration_council.strip()} ({application.profession})"
    # A changed registration must be checked again.
    record.registration_verified = False
    if (record.role or "").lower() == "clinician":
        record.role = "patient"
    db.commit()
    audit_service.record("clinician.apply", actor_id=user.id, subject_user_id=user.id,
                         ip=client_key(request))
    return _status(record)


@router.get("/pending", dependencies=[Depends(require_admin)])
async def pending(db: Session = Depends(get_db)) -> dict:
    rows = db.execute(select(User).where(User.registration_number.is_not(None),
                                         User.registration_verified.is_(False))).scalars().all()
    return {"items": [{"user_id": u.id, "name": u.name, "email": u.email,
                       "registration_number": u.registration_number,
                       "registration_council": u.registration_council} for u in rows]}


class Decision(BaseModel):
    approve: bool
    note: str = Field(default="", max_length=300)


@router.post("/{user_id}/verify")
async def verify(user_id: str, decision: Decision, request: Request,
                 admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    record = db.get(User, user_id)
    if record is None or not record.registration_number:
        raise HTTPException(status_code=404, detail="No application for this account.")
    if decision.approve:
        record.role = "clinician"
        record.registration_verified = True
    else:
        record.role = "patient"
        record.registration_verified = False
        record.registration_number = None
        record.registration_council = None
    db.commit()
    audit_service.record("clinician.verify" if decision.approve else "clinician.reject",
                         actor_id=admin.id, subject_user_id=user_id,
                         detail={"note": decision.note[:300]}, ip=client_key(request))
    return _status(record)
