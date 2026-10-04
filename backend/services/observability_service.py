"""
Operational metrics for communication, reminders, voice assistant, and clinic workflows.

Every figure is a SQL COUNT / GROUP BY over the whole scope. The snapshot
used to load at most 500 rows per table and count those in Python, so past
500 messages every KPI silently described a sample -- "3 high-risk alerts"
when there were thirty.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select

from backend.models.db_models import AdherenceLog, CommunicationMessage, Reminder
from backend.services.communication_service import communication_provider_status
from backend.services.database import SessionLocal
from backend.services.storage_service import _model_to_dict


def _scoped(stmt, model, user_id: str | None, user_ids: list[str] | None):
    if user_id is not None:
        return stmt.where(model.user_id == user_id)
    if user_ids is not None:
        # An empty care team matches nothing (SQL `IN ()` is false), not everyone.
        return stmt.where(model.user_id.in_(user_ids))
    return stmt


def _grouped(db, model, column, user_id, user_ids, *conditions) -> dict[str, int]:
    stmt = _scoped(select(column, func.count()).group_by(column), model, user_id, user_ids)
    for condition in conditions:
        stmt = stmt.where(condition)
    return {(key if key is not None else "unknown"): count for key, count in db.execute(stmt).all()}


def build_observability_snapshot(user_id: str | None = None,
                                 user_ids: list[str] | None = None) -> dict[str, Any]:
    """One user, a set of users (a clinician's care team), or everyone (admins)."""
    CM = CommunicationMessage
    with SessionLocal() as db:
        by_direction = _grouped(db, CM, CM.direction, user_id, user_ids)
        by_status = _grouped(db, CM, CM.status, user_id, user_ids)
        by_channel = _grouped(db, CM, CM.channel, user_id, user_ids)
        by_risk = _grouped(db, CM, CM.risk_level, user_id, user_ids)
        by_intent = _grouped(db, CM, func.coalesce(CM.intent, "none"), user_id, user_ids,
                             CM.direction == "inbound")
        sent_outbound = db.execute(_scoped(
            select(func.count()).select_from(CM).where(CM.direction == "outbound", CM.status == "sent"),
            CM, user_id, user_ids)).scalar_one()
        adherence = _grouped(db, AdherenceLog, AdherenceLog.status, user_id, user_ids)
        reminders_by_type = _grouped(db, Reminder, Reminder.reminder_type, user_id, user_ids)
        active_reminders = db.execute(_scoped(
            select(func.count()).select_from(Reminder).where(Reminder.enabled.is_(True)),
            Reminder, user_id, user_ids)).scalar_one()
        recent = db.execute(_scoped(
            select(CM).order_by(CM.created_at.desc(), CM.id.desc()).limit(20), CM, user_id, user_ids)
        ).scalars().all()
        recent_events = [_model_to_dict(row) for row in reversed(recent)]

    total = sum(by_direction.values())
    inbound = by_direction.get("inbound", 0)
    outbound = by_direction.get("outbound", 0)
    voice = by_channel.get("voice", 0)
    high_risk = by_risk.get("high", 0)
    medium_risk = by_risk.get("medium", 0)
    adherence_total = sum(adherence.values())
    completed = adherence.get("completed", 0)
    skipped = adherence.get("skipped", 0)

    reply_rate = round((inbound / outbound) * 100, 1) if outbound else 0.0
    delivery_success = round((sent_outbound / outbound) * 100, 1) if outbound else 0.0
    adherence_completion = round((completed / adherence_total) * 100, 1) if adherence_total else 0.0

    return {
        "scope": user_id or ("care_team" if user_ids is not None else "all_users"),
        "kpis": {
            "total_messages": total,
            "outbound_messages": outbound,
            "inbound_messages": inbound,
            "reply_rate_percent": reply_rate,
            "delivery_success_percent": delivery_success,
            "voice_interactions": voice,
            "active_reminders": active_reminders,
            "adherence_completion_percent": adherence_completion,
            "high_risk_alerts": high_risk,
            "medium_risk_alerts": medium_risk,
        },
        "breakdowns": {
            "by_channel": by_channel,
            "by_status": by_status,
            "by_direction": by_direction,
            "by_intent": by_intent,
            "by_risk": by_risk,
            "reminders_by_type": reminders_by_type,
        },
        "alerts": _observability_alerts(reply_rate, delivery_success, high_risk, skipped),
        "recent_events": recent_events,
        "demo_readiness": _demo_readiness(by_direction, by_risk, voice, sum(reminders_by_type.values())),
        "provider_status": communication_provider_status(),
    }


def _observability_alerts(reply_rate: float, delivery_success: float, high_risk: int, skipped: int) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    if high_risk:
        alerts.append({"priority": "high", "message": f"{high_risk} high-risk patient messages need clinician review."})
    if reply_rate < 25 and delivery_success > 0:
        alerts.append({"priority": "medium", "message": "Reply rate is low. Consider clearer reminder copy or a voice follow-up."})
    if delivery_success < 90 and delivery_success > 0:
        alerts.append({"priority": "medium", "message": "Delivery success is below target for an operational communication system."})
    if skipped >= 3:
        alerts.append({"priority": "medium", "message": f"{skipped} skipped adherence logs detected."})
    return alerts


def _demo_readiness(by_direction: dict[str, int], by_risk: dict[str, int], voice: int, reminders: int) -> dict[str, Any]:
    checks = {
        "has_outbound_message": by_direction.get("outbound", 0) > 0,
        "has_inbound_reply": by_direction.get("inbound", 0) > 0,
        "has_voice_interaction": voice > 0,
        "has_saved_reminder": reminders > 0,
        "has_risk_signal": by_risk.get("medium", 0) + by_risk.get("high", 0) > 0,
    }
    score = round(sum(1 for ok in checks.values() if ok) / len(checks) * 100, 1)
    return {"score_percent": score, "checks": checks}
