"""
services/reminder_scheduler.py

Sends saved reminders at their time, in India Standard Time.

Reminders were saved and never sent unless someone pressed "dispatch" in the
clinic console. A reminder whose schedule contains a time ("08:30", "daily
at 8:30", "every day 20:15") is now sent once a day at that IST time, through
services/messaging.deliver (template, verified number, consent). A schedule
without a time is not sent automatically and the reminder list says so.

The loop runs in the API process (main.py lifespan), checking each minute
and sending anything due in the last CATCH_UP window that has not gone out
today -- so a restart does not lose the morning's reminders, and nothing is
sent twice. With more than one worker or instance, move this to a single
scheduler process (or arq/APScheduler with a shared job store) first.
"""
from __future__ import annotations

import re
from datetime import datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select

from backend.models.db_models import CommunicationMessage, Reminder
from backend.services.database import SessionLocal

IST = ZoneInfo("Asia/Kolkata")
CATCH_UP = timedelta(minutes=15)
_TIME = re.compile(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\s*(am|pm)?\b", re.IGNORECASE)


def scheduled_time(schedule: str | None) -> time | None:
    """The daily time in a free-text schedule, or None."""
    match = _TIME.search(schedule or "")
    if not match:
        return None
    hour, minute, meridiem = int(match.group(1)), int(match.group(2)), (match.group(3) or "").lower()
    if meridiem == "pm" and hour < 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0
    return time(hour, minute) if hour < 24 else None


def _sent_today(db, reminder_id: str, day_start_utc: datetime) -> bool:
    return db.execute(select(CommunicationMessage.id).where(
        CommunicationMessage.related_reminder_id == reminder_id,
        CommunicationMessage.direction == "outbound",
        CommunicationMessage.created_at >= day_start_utc,
    ).limit(1)).first() is not None


def due_reminders(now: datetime | None = None) -> list[dict[str, Any]]:
    from backend.services.storage_service import _model_to_dict

    now_ist = (now or datetime.now(timezone.utc)).astimezone(IST)
    day_start = datetime.combine(now_ist.date(), time(0, 0), tzinfo=IST).astimezone(timezone.utc)
    due = []
    with SessionLocal() as db:
        for reminder in db.execute(select(Reminder).where(Reminder.enabled.is_(True))).scalars():
            at = scheduled_time(reminder.schedule or reminder.time)
            if at is None:
                continue
            when = datetime.combine(now_ist.date(), at, tzinfo=IST)
            if when <= now_ist < when + CATCH_UP and not _sent_today(db, reminder.id, day_start):
                due.append(_model_to_dict(reminder))
    return due


def run_once(now: datetime | None = None) -> dict[str, int]:
    from backend.services.reminder_automation_service import dispatch_reminder

    results = [dispatch_reminder(reminder) for reminder in due_reminders(now)]
    return {"due": len(results), "sent": sum(1 for r in results if r.get("sent"))}
