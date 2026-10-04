"""
services/care_team.py

Which clinician may see which patient.

Any account with the clinician role used to see every patient on the
platform: the whole roster on /api/clinic/overview, and any patient's record
by id. Access now needs all of:

  1. a verified clinician (registration checked by an admin -- Telemedicine
     Practice Guidelines 2020 limit counselling to registered practitioners);
  2. an active care_team row linking that clinician to the patient;
  3. the patient's *explicit*, current consent to clinician sharing (DPDP
     Act 2023 s.6). Unlike other purposes, "never asked" does not count.

Condition 3 is checked on every read, not only when the link is made, so
withdrawing consent cuts access at once without touching care_team.

Admins are a triage role: they can see every patient, so that an "Ask a
dietitian" request from someone without a care team still reaches a human.
Every admin and clinician read is audited (routers/clinic_router.py).
"""
from __future__ import annotations

from sqlalchemy import select

from backend.models.db_models import CareTeam, Consent, User
from backend.services import consent_service
from backend.services.database import SessionLocal

PURPOSE = "clinician_sharing"


class CareTeamError(ValueError):
    """A link that may not be made; the message is safe to show the patient."""


def is_verified_clinician(user: User | None) -> bool:
    return bool(user and user.is_active and (user.role or "").lower() == "clinician"
                and user.registration_verified)


def is_admin(user: User | None) -> bool:
    return bool(user and user.is_active and (user.role or "").lower() == "admin")


def sharing_granted(patient_id: str) -> bool:
    """Explicit and current consent only; an account never asked is not sharing."""
    decision = consent_service.current(patient_id).get(PURPOSE)
    return bool(decision and decision["granted"])


def _linked_patient_ids(clinician_id: str) -> list[str]:
    with SessionLocal() as db:
        return list(db.execute(
            select(CareTeam.patient_id).where(CareTeam.clinician_id == clinician_id,
                                              CareTeam.active.is_(True))
        ).scalars())


def visible_patient_ids(viewer: User) -> list[str] | None:
    """
    Patients `viewer` may read. None means every patient (admins only); an
    empty list means none.
    """
    if is_admin(viewer):
        return None
    if not is_verified_clinician(viewer):
        return []
    return sorted({pid for pid in _linked_patient_ids(viewer.id) if sharing_granted(pid)})


def can_view(viewer: User, patient_id: str) -> bool:
    if is_admin(viewer):
        return True
    if not is_verified_clinician(viewer):
        return False
    return patient_id in _linked_patient_ids(viewer.id) and sharing_granted(patient_id)


def _sharing_consent_id(db, patient_id: str) -> str | None:
    row = db.execute(
        select(Consent).where(Consent.user_id == patient_id, Consent.purpose == PURPOSE,
                              Consent.granted.is_(True), Consent.withdrawn_at.is_(None))
        .order_by(Consent.recorded_at.desc())
    ).scalars().first()
    return row.id if row else None


def link(patient_id: str, clinician_email: str) -> dict:
    """Patient-initiated: add a verified clinician to the patient's care team."""
    with SessionLocal() as db:
        consent_id = _sharing_consent_id(db, patient_id)
        if consent_id is None:
            raise CareTeamError("Turn on 'Share with my care team' in your privacy choices first.")
        clinician = db.execute(
            select(User).where(User.email == clinician_email.strip().lower())
        ).scalars().first()
        if not is_verified_clinician(clinician) or clinician.id == patient_id:
            raise CareTeamError("No verified clinician uses that email address.")
        row = db.execute(select(CareTeam).where(CareTeam.patient_id == patient_id,
                                                CareTeam.clinician_id == clinician.id)).scalars().first()
        if row is None:
            row = CareTeam(patient_id=patient_id, clinician_id=clinician.id)
            db.add(row)
        row.active = True
        row.consent_id = consent_id
        db.commit()
        return {"clinician_id": clinician.id, "name": clinician.name,
                "registration_council": clinician.registration_council}


def unlink(patient_id: str, clinician_id: str) -> bool:
    with SessionLocal() as db:
        row = db.execute(select(CareTeam).where(CareTeam.patient_id == patient_id,
                                                CareTeam.clinician_id == clinician_id,
                                                CareTeam.active.is_(True))).scalars().first()
        if row is None:
            return False
        row.active = False
        db.commit()
        return True


def team_of(patient_id: str) -> list[dict]:
    with SessionLocal() as db:
        rows = db.execute(
            select(User).join(CareTeam, CareTeam.clinician_id == User.id)
            .where(CareTeam.patient_id == patient_id, CareTeam.active.is_(True))
        ).scalars().all()
        return [{"clinician_id": u.id, "name": u.name, "registration_council": u.registration_council}
                for u in rows]
