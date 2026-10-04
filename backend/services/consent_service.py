"""
services/consent_service.py
===========================

Itemised, versioned, withdrawable consent (Digital Personal Data Protection
Act 2023 s.6 and the DPDP Rules 2025, full compliance due 13 May 2027).

Nothing recorded consent before. Each purpose below is asked separately; a
decision is a new row (with the notice version the person saw), and
withdrawal timestamps the earlier row rather than deleting it, so the record
of what was agreed survives.

Accounts created before consent existed have no rows. They are asked on
their next visit (`needs_consent`). Until they answer, features keep working
-- switching everything off on deploy would strand current users -- but an
explicit refusal or withdrawal is enforced immediately.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from backend.models.db_models import Consent
from backend.services.database import SessionLocal

#: Bump when the privacy notice text changes; people are asked again.
NOTICE_VERSION = "2026-10"

PURPOSES: dict[str, dict[str, Any]] = {
    "core_service": {
        "required": True,
        "title": "Run my nutrition plan",
        "description": "Store my health profile, targets, logs and plans to provide the service.",
    },
    "ai_processing": {
        "required": False,
        "title": "Use AI providers",
        "description": (
            "Send my health details (never my name or contact details) to the AI providers listed "
            "in the privacy notice, to generate meal plans, coach answers and photo/report reading. "
            "Without this, plans use standard templates and AI features are off."
        ),
    },
    "clinician_sharing": {
        "required": False,
        "title": "Share with my care team",
        "description": "Let clinicians on my care team see my profile, logs and messages.",
    },
    "reminders": {
        "required": False,
        "title": "Reminders",
        "description": "Send me meal, water and check-in reminders (in-app, SMS or WhatsApp).",
    },
    "research": {
        "required": False,
        "title": "Improve the service",
        "description": "Use my data, de-identified, to evaluate and improve the service.",
    },
    "guardian_consent": {
        "required": False,
        "title": "Parent or guardian consent (under 18)",
        "description": "I am the parent or lawful guardian of this user and I consent on their behalf.",
    },
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def current(user_id: str) -> dict[str, dict[str, Any]]:
    """Latest decision per purpose: {purpose: {granted, recorded_at, notice_version}}."""
    with SessionLocal() as db:
        rows = db.execute(
            select(Consent).where(Consent.user_id == user_id).order_by(Consent.recorded_at)
        ).scalars().all()
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        latest[row.purpose] = {
            "granted": bool(row.granted) and row.withdrawn_at is None,
            "recorded_at": row.recorded_at.isoformat() if row.recorded_at else None,
            "notice_version": row.notice_version,
        }
    return latest


def needs_consent(user_id: str) -> bool:
    decisions = current(user_id)
    core = decisions.get("core_service")
    return core is None or not core["granted"] or core["notice_version"] != NOTICE_VERSION


def record(user_id: str, decisions: dict[str, bool]) -> dict[str, dict[str, Any]]:
    """Record one decision per purpose; withdraw earlier grants that are now refused."""
    unknown = set(decisions) - set(PURPOSES)
    if unknown:
        raise ValueError(f"Unknown consent purpose(s): {', '.join(sorted(unknown))}")
    with SessionLocal() as db:
        for purpose, granted in decisions.items():
            if not granted:
                for row in db.execute(select(Consent).where(
                    Consent.user_id == user_id, Consent.purpose == purpose,
                    Consent.granted.is_(True), Consent.withdrawn_at.is_(None),
                )).scalars():
                    row.withdrawn_at = _now()
            db.add(Consent(user_id=user_id, purpose=purpose, notice_version=NOTICE_VERSION,
                           granted=bool(granted)))
        db.commit()
    return current(user_id)


def has(user_id: str, purpose: str) -> bool:
    """
    Whether `purpose` may proceed for this user. Explicitly refused or
    withdrawn -> False. Never asked (accounts from before consent existed)
    -> True for now; they are prompted through `needs_consent`.
    """
    decision = current(user_id).get(purpose)
    if decision is None:
        return purpose != "guardian_consent"
    return bool(decision["granted"])


def purposes_view(user_id: str) -> dict[str, Any]:
    decisions = current(user_id)
    return {
        "notice_version": NOTICE_VERSION,
        "needs_consent": needs_consent(user_id),
        "purposes": [
            {"purpose": key, **meta, **decisions.get(key, {"granted": None, "recorded_at": None})}
            for key, meta in PURPOSES.items()
        ],
    }
