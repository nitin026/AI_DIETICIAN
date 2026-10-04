"""Mock communication endpoints for SMS, WhatsApp, voice, and in-app workflows."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend.deps import assert_can_access, current_user_id

from backend.models.request_models import CommunicationInboundRequest, CommunicationSendRequest
from backend.services import messaging
from backend.services.communication_service import communication_provider_status, history, metrics

router = APIRouter(dependencies=[Depends(current_user_id)])


@router.post("/send-reminder")
async def send_reminder(
    request: CommunicationSendRequest,
    auth_id: str = Depends(current_user_id),
) -> dict:
    user_id = assert_can_access(request.user_id, auth_id)
    try:
        return messaging.deliver(user_id, request.channel, request.message_type,
                                 related_reminder_id=request.related_reminder_id)
    except messaging.MessagingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/inbound-reply")
async def inbound_reply(
    request: CommunicationInboundRequest,
    auth_id: str = Depends(current_user_id),
) -> dict:
    # The account's own reply (in-app, or a simulated one in the console);
    # STOP works here exactly as it does on WhatsApp.
    user_id = assert_can_access(request.user_id, auth_id)
    return messaging.handle_inbound(user_id, request.channel, request.content)


@router.get("/history/{user_id}")
async def communication_history(user_id: str, auth_id: str = Depends(current_user_id)) -> dict:
    return {"items": history(assert_can_access(user_id, auth_id))}


@router.get("/metrics")
async def communication_metrics(auth_id: str = Depends(current_user_id)) -> dict:
    # Always scoped to the caller. The unscoped, all-user roll-up lives on the
    # clinician-gated /api/observability/snapshot.
    return metrics(auth_id)


@router.get("/provider/status")
async def provider_status() -> dict:
    return communication_provider_status()
