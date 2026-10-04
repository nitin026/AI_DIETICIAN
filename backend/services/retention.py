"""
services/retention.py

Data is kept only as long as it is needed (DPDP Act 2023 s.8(7)). Chat
history was kept forever. Messages older than CHAT_RETENTION_DAYS are
deleted; audit events older than AUDIT_RETENTION_DAYS likewise. Logs and
health records the person relies on (profile, food logs, lab observations)
are kept until they delete their account.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from loguru import logger
from sqlalchemy import delete

from backend.models.db_models import AuditEvent, ChatMessage
from backend.services.database import SessionLocal


def chat_retention_days() -> int:
    return int(os.environ.get("CHAT_RETENTION_DAYS", "365"))


def audit_retention_days() -> int:
    # Long enough to investigate a breach found late.
    return int(os.environ.get("AUDIT_RETENTION_DAYS", "730"))


def purge_expired() -> dict[str, int]:
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        chats = db.execute(delete(ChatMessage).where(
            ChatMessage.created_at < now - timedelta(days=chat_retention_days()))).rowcount
        audits = db.execute(delete(AuditEvent).where(
            AuditEvent.created_at < now - timedelta(days=audit_retention_days()))).rowcount
        db.commit()
    if chats or audits:
        logger.info("Retention: removed {} chat messages and {} audit events", chats, audits)
    return {"chat_messages": chats, "audit_events": audits}
