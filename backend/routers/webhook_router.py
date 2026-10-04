"""
routers/webhook_router.py

Inbound WhatsApp messages and delivery receipts (Meta Cloud API webhooks).

No session token here -- Meta calls this -- so every POST must carry a valid
X-Hub-Signature-256 HMAC of the raw body under the app secret. Without the
secret configured, every request is refused (fail closed). Messages from a
number not verified on an account are acknowledged and dropped.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from loguru import logger

from backend.config import get_settings
from backend.services import messaging

router = APIRouter()


@router.get("/whatsapp", response_class=PlainTextResponse)
async def whatsapp_subscribe(mode: str = Query(alias="hub.mode", default=""),
                             token: str = Query(alias="hub.verify_token", default=""),
                             challenge: str = Query(alias="hub.challenge", default="")) -> str:
    """Meta's one-time subscription check."""
    expected = get_settings().whatsapp_verify_token
    if mode != "subscribe" or not expected or token != expected:
        raise HTTPException(status_code=403, detail="Verification failed.")
    return challenge


@router.post("/whatsapp")
async def whatsapp_inbound(request: Request) -> dict:
    raw = await request.body()
    if len(raw) > 256 * 1024:
        raise HTTPException(status_code=413, detail="Payload too large.")
    if not get_settings().whatsapp_app_secret:
        raise HTTPException(status_code=503, detail="Webhook not configured.")
    if not messaging.verify_meta_signature(raw, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=401, detail="Bad signature.")
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Not JSON.") from exc

    handled = 0
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            for receipt in value.get("statuses") or []:
                if receipt.get("id") and receipt.get("status"):
                    messaging.update_status(receipt["id"], receipt["status"])
            for message in value.get("messages") or []:
                user_id = messaging.user_for_phone(message.get("from", ""))
                if user_id is None:
                    continue        # not a verified number on any account
                if message.get("type") == "text":
                    text = (message.get("text") or {}).get("body", "")
                elif message.get("type") == "button":
                    text = (message.get("button") or {}).get("text", "")
                else:
                    continue        # images, audio etc. are not handled on this channel
                messaging.handle_inbound(user_id, "whatsapp", text, message.get("id"))
                handled += 1
    if handled:
        logger.info("WhatsApp webhook: {} message(s) handled", handled)
    # Meta retries anything but a quick 200.
    return {"received": True}
