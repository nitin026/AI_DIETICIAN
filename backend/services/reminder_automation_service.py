"""Reminder automation helpers for clinic-style patient follow-up workflows."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from backend.deps import UNASSIGNED_USER_ID
from backend.services import messaging
from backend.services.storage_service import storage


def reminder_templates() -> dict[str, str]:
    """The exact texts that are sent (and must be registered with WhatsApp/DLT)."""
    return {kind: messaging.TEMPLATES[kind]["text"] for kind in messaging.REMINDER_KINDS}


def reminder_params(reminder: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    metadata = reminder.get("metadata") or {}
    kind = reminder.get("reminder_type")
    kind = kind if kind in messaging.REMINDER_KINDS else "adherence"
    return kind, {
        "meal_type": metadata.get("meal_type") or "meal",
        "meal_name": metadata.get("meal_name") or reminder.get("title") or "your planned meal",
        "supplement_name": metadata.get("supplement_name") or reminder.get("title") or "your supplement",
    }


def active_reminders(user_id: str | None = None) -> list[dict[str, Any]]:
    reminders = storage.list_records("reminders", user_id)
    return [item for item in reminders if item.get("enabled", item.get("is_active", True))]


def dispatch_reminder(reminder: dict[str, Any]) -> dict[str, Any]:
    """Send one reminder now, to its owner's verified number, if they consented."""
    kind, params = reminder_params(reminder)
    try:
        return messaging.deliver(reminder.get("user_id", UNASSIGNED_USER_ID), reminder.get("channel") or "in_app",
                                 kind, params, related_reminder_id=reminder.get("id"))
    except messaging.MessagingError as exc:
        return {"sent": False, "status": "refused", "reason": str(exc), "reminder_id": reminder.get("id")}


def dispatch_active_reminders(user_id: str | None = None) -> dict[str, Any]:
    results = [dispatch_reminder(reminder) for reminder in active_reminders(user_id)]
    return {"dispatched": sum(1 for r in results if r.get("sent")), "items": results}


def adherence_record_from_reply(message: dict[str, Any]) -> dict[str, Any] | None:
    intent = message.get("intent")
    if intent not in {"adherence_completed", "adherence_skipped"}:
        return None
    metadata = message.get("metadata") or {}
    status = "completed" if intent == "adherence_completed" else "skipped"
    return {
        "user_id": message.get("user_id", UNASSIGNED_USER_ID),
        # The reply's date in India, not UTC (before 05:30 IST that was yesterday).
        "date": datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
        "meal_type": metadata.get("meal_type") or metadata.get("reminder_type") or "check_in",
        "meal_name": metadata.get("meal_name") or metadata.get("reminder_title") or "Communication check-in",
        "status": status,
        "notes": f"Auto-logged from {message.get('channel')} reply: {message.get('content')}",
    }
