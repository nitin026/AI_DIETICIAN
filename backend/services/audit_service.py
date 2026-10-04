"""
services/audit_service.py

Append-only audit log of security-relevant actions. Nothing recorded who
read which patient, who exported or deleted data, or who signed in, so a
breach could be neither detected nor scoped -- and the DPDP Rules 2025 require
notifying the Board and affected people within 72 hours.

Details carry ids and categories, never health content.
"""
from __future__ import annotations

from typing import Any

from loguru import logger

from backend.models.db_models import AuditEvent
from backend.services.database import SessionLocal


def record(action: str, actor_id: str | None = None, subject_user_id: str | None = None,
           detail: dict[str, Any] | None = None, ip: str | None = None) -> None:
    """Write one event. Never raises: an audit failure is logged, not fatal."""
    try:
        with SessionLocal() as db:
            db.add(AuditEvent(actor_id=actor_id, action=action, subject_user_id=subject_user_id,
                              detail=detail or {}, ip=ip))
            db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.error("Audit event '{}' could not be written: {}", action, type(exc).__name__)


def events_for(user_id: str, limit: int = 200) -> list[dict[str, Any]]:
    """Events where the user is the actor or the subject (for their own export)."""
    from sqlalchemy import or_, select

    with SessionLocal() as db:
        rows = db.execute(
            select(AuditEvent)
            .where(or_(AuditEvent.actor_id == user_id, AuditEvent.subject_user_id == user_id))
            .order_by(AuditEvent.created_at.desc())
            .limit(limit)
        ).scalars().all()
    return [{"action": r.action, "actor_id": r.actor_id, "subject_user_id": r.subject_user_id,
             "detail": r.detail, "created_at": r.created_at.isoformat() if r.created_at else None}
            for r in rows]
