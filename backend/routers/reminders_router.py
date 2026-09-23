"""Reminder and notification architecture endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend.deps import assert_can_access, current_user_id

from backend.models.request_models import ReminderRequest
from backend.services.storage_service import storage
from backend.services.reminder_automation_service import active_reminders, dispatch_active_reminders, dispatch_reminder, reminder_templates

router = APIRouter(dependencies=[Depends(current_user_id)])


@router.post("")
async def create_reminder(
    request: ReminderRequest,
    auth_id: str = Depends(current_user_id),
) -> dict:
    payload = request.model_dump()
    payload["user_id"] = assert_can_access(request.user_id, auth_id)
    reminder = storage.append("notifications", payload)
    return {
        "saved": True,
        "reminder": reminder,
        "delivery_note": (
            "In-app reminders are stored now. Email, push, and WhatsApp can be wired "
            "through this channel field without changing the frontend contract."
        ),
    }


@router.get("/{user_id}")
async def list_reminders(user_id: str, auth_id: str = Depends(current_user_id)) -> dict:
    return {"items": storage.list_records("notifications", assert_can_access(user_id, auth_id))}

@router.get("/templates/list")
async def list_reminder_templates() -> dict:
    return {"templates": reminder_templates()}


@router.get("/active/{user_id}")
async def list_active_reminders(user_id: str, auth_id: str = Depends(current_user_id)) -> dict:
    return {"items": active_reminders(assert_can_access(user_id, auth_id))}


@router.post("/dispatch/{reminder_id}")
async def dispatch_single_reminder(reminder_id: str, auth_id: str = Depends(current_user_id)) -> dict:
    # Scoped to the caller's own reminders: listing every reminder and matching
    # by id alone would let anyone dispatch messages on another user's behalf.
    reminders = storage.list_records("reminders", auth_id)
    reminder = next((item for item in reminders if item.get("id") == reminder_id), None)
    if not reminder:
        raise HTTPException(status_code=404, detail="Reminder not found")
    return dispatch_reminder(reminder)


@router.post("/dispatch-active")
async def dispatch_all_active_reminders(
    user_id: str | None = None,
    auth_id: str = Depends(current_user_id),
) -> dict:
    return dispatch_active_reminders(assert_can_access(user_id, auth_id))
