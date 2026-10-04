"""
services/messaging.py

Reminders and replies over WhatsApp, SMS and in-app.

What this replaces. The "send reminder" endpoint took a free-text recipient
and a free-text body from the browser, so any signed-in account could send
any text to any phone number under the service's name. Reminders went to a
placeholder "+91XXXXXXXXXX". The only real-looking provider was a Plivo stub
that never sent anything, and nothing received replies.

The rules now:

* **Fixed templates only.** Every outgoing text is one of TEMPLATES, with
  short, sanitised variables -- the shape WhatsApp requires (pre-approved
  message templates outside the 24-hour window) and TRAI's DLT regulations
  require for SMS (TCCCPR 2018: each SMS must match a registered template).
* **To the verified number only.** The recipient is always the account's
  phone, confirmed by a one-time code. Nobody can type a recipient.
* **Only with consent.** The "reminders" purpose must have been explicitly
  granted; "never asked" is not enough to message someone's phone.
* **STOP works.** Opt-out words in English, Hinglish and Hindi withdraw the
  reminders consent at once.
* **Fail closed.** A channel whose credentials or template id are missing is
  recorded as "not_configured", never silently "sent".

The HTTP adapters follow the Meta WhatsApp Cloud API (POST /{phone-number-id}
/messages, type "template") and the MSG91 Flow API (v5). Check both against
the providers' current documentation and run them against a test number
before relying on them; the tests here exercise them through a mock
transport only.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import httpx
from loguru import logger
from sqlalchemy import select

from backend.config import get_settings
from backend.models.db_models import User
from backend.services.database import SessionLocal

# ── Templates ───────────────────────────────────────────────────────────────
# `text` is what is stored and shown in-app, and what the registered
# WhatsApp/DLT templates must say. `{n}` placeholders map to `params` in order.
# Hydration names no volume: a fixed amount is unsafe for people on a fluid
# restriction (heart failure, dialysis), so it defers to their own advice.
TEMPLATES: dict[str, dict[str, Any]] = {
    "meal": {"whatsapp": "meal_reminder_v1", "params": ["name", "meal_type", "meal_name"],
             "text": "Hi {0}, time for your {1}: {2}. Reply 1 if done, 2 if skipped, 3 for an option. "
                     "Reply STOP to end reminders."},
    "hydration": {"whatsapp": "hydration_reminder_v1", "params": ["name"],
                  "text": "Hi {0}, a reminder to drink water as your doctor advised. Reply 1 when done. "
                          "Reply STOP to end reminders."},
    "supplement": {"whatsapp": "supplement_reminder_v1", "params": ["name", "supplement_name"],
                   "text": "Hi {0}, reminder: {1}, as prescribed. Reply 1 if taken, 2 if skipped. "
                           "Reply STOP to end reminders."},
    "adherence": {"whatsapp": "checkin_reminder_v1", "params": ["name"],
                  "text": "Hi {0}, did you follow your meal plan today? Reply 1 yes, 2 no, 3 if you need help. "
                          "Reply STOP to end reminders."},
    "follow_up": {"whatsapp": "followup_reminder_v1", "params": ["name"],
                  "text": "Hi {0}, your dietitian follow-up is due. Reply CALL for a callback. "
                          "Reply STOP to end reminders."},
    "otp": {"whatsapp": "verification_code_v1", "params": ["code"],
            "text": "{0} is your AI Dietitian verification code. It expires in 10 minutes. Do not share it."},
    "opt_out": {"whatsapp": "optout_confirmation_v1", "params": [],
                "text": "You will not get any more reminders. You can turn them back on in the app."},
}
REMINDER_KINDS = ("meal", "hydration", "supplement", "adherence", "follow_up")

#: DLT variables are limited to 30 characters; links and numbers in a
#: variable are how templates get abused for spam, so only words pass.
_PARAM_CHARS = re.compile(r"[^\w\s,.()'&/-]", re.UNICODE)


def clean_param(value: Any, limit: int = 30) -> str:
    text = unicodedata.normalize("NFC", str(value or "")).strip()
    text = re.sub(r"https?://\S+|www\.\S+", "", text)
    text = _PARAM_CHARS.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit] or "-"


def render(kind: str, params: dict[str, Any]) -> tuple[str, list[str]]:
    template = TEMPLATES[kind]
    values = [params.get("code", "") if p == "code" else clean_param(params.get(p)) for p in template["params"]]
    return template["text"].format(*values), values


# ── Phone numbers ───────────────────────────────────────────────────────────

_INDIAN_MOBILE = re.compile(r"^[6-9]\d{9}$")


def normalise_phone(raw: str) -> str | None:
    """'+91 98123-45678', '098123 45678', '9812345678' -> '+919812345678'."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    return f"+91{digits}" if _INDIAN_MOBILE.match(digits) else None


# ── Providers ───────────────────────────────────────────────────────────────

@dataclass
class Delivery:
    status: str                       # sent | not_configured | failed
    provider: str
    provider_message_id: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


class MockProvider:
    name = "mock"

    def send(self, channel: str, to: str, kind: str, values: list[str], text: str) -> Delivery:
        return Delivery("sent", self.name, f"mock_{channel}_{uuid4().hex[:12]}",
                        {"note": "Recorded only; mock mode makes no network calls."})


class MetaWhatsAppProvider:
    name = "meta_whatsapp"

    def __init__(self, client: httpx.Client | None = None) -> None:
        self.settings = get_settings()
        self.client = client

    def missing(self) -> list[str]:
        return [k.upper() for k in ("whatsapp_token", "whatsapp_phone_number_id")
                if not getattr(self.settings, k)]

    def send(self, channel: str, to: str, kind: str, values: list[str], text: str) -> Delivery:
        if self.missing():
            return Delivery("not_configured", self.name, detail={"missing": self.missing()})
        s = self.settings
        body = {
            "messaging_product": "whatsapp",
            "to": to.lstrip("+"),
            "type": "template",
            "template": {
                "name": TEMPLATES[kind]["whatsapp"],
                "language": {"code": s.whatsapp_template_language},
                "components": [{"type": "body",
                                "parameters": [{"type": "text", "text": v} for v in values]}] if values else [],
            },
        }
        url = f"https://graph.facebook.com/{s.whatsapp_graph_version}/{s.whatsapp_phone_number_id}/messages"
        try:
            client = self.client or httpx.Client(timeout=10)
            resp = client.post(url, json=body, headers={"Authorization": f"Bearer {s.whatsapp_token}"})
            resp.raise_for_status()
            message_id = (resp.json().get("messages") or [{}])[0].get("id")
            return Delivery("sent", self.name, message_id)
        except httpx.HTTPError as exc:
            logger.warning("WhatsApp send failed: {}", type(exc).__name__)
            return Delivery("failed", self.name, detail={"error": type(exc).__name__})


class Msg91SmsProvider:
    name = "msg91_sms"
    URL = "https://control.msg91.com/api/v5/flow"

    def __init__(self, client: httpx.Client | None = None) -> None:
        self.settings = get_settings()
        self.client = client

    def send(self, channel: str, to: str, kind: str, values: list[str], text: str) -> Delivery:
        template_id = self.settings.sms_dlt_templates.get(kind)
        if not self.settings.msg91_auth_key or not template_id:
            # TRAI DLT: an SMS without its registered template is blocked by
            # the operator anyway; refusing here keeps the record honest.
            return Delivery("not_configured", self.name,
                            detail={"missing": ["MSG91_AUTH_KEY"] if not self.settings.msg91_auth_key
                                    else [f"SMS_DLT_TEMPLATES[{kind}]"]})
        recipient = {"mobiles": to.lstrip("+"), **{f"VAR{i + 1}": v for i, v in enumerate(values)}}
        try:
            client = self.client or httpx.Client(timeout=10)
            resp = client.post(self.URL, json={"template_id": template_id, "short_url": "0",
                                               "recipients": [recipient]},
                               headers={"authkey": self.settings.msg91_auth_key})
            resp.raise_for_status()
            data = resp.json()
            if data.get("type") != "success":
                return Delivery("failed", self.name, detail={"error": "provider_rejected"})
            return Delivery("sent", self.name, data.get("message"))
        except httpx.HTTPError as exc:
            logger.warning("SMS send failed: {}", type(exc).__name__)
            return Delivery("failed", self.name, detail={"error": type(exc).__name__})


def provider_for(channel: str):
    if get_settings().communication_provider.lower() != "live":
        return MockProvider()
    return MetaWhatsAppProvider() if channel == "whatsapp" else Msg91SmsProvider()


def status() -> dict[str, Any]:
    s = get_settings()
    live = s.communication_provider.lower() == "live"
    wa_missing = MetaWhatsAppProvider().missing()
    sms_missing = [k for k in REMINDER_KINDS + ("otp",) if k not in s.sms_dlt_templates]
    return {
        "provider": "live" if live else "mock",
        "ready": True if not live else not wa_missing or (bool(s.msg91_auth_key) and not sms_missing),
        "mode": "live" if live else "local_demo",
        "supports": ["whatsapp", "sms", "in_app"],
        "whatsapp": {"configured": not wa_missing, "missing": wa_missing,
                     "webhook_signed": bool(s.whatsapp_app_secret)},
        "sms": {"configured": bool(s.msg91_auth_key), "dlt_templates_missing": sms_missing},
        "notes": "Mock mode records messages without sending." if not live else
                 "Templates must be approved by Meta and registered on DLT with the exact text in services/messaging.py.",
    }


# ── Sending ─────────────────────────────────────────────────────────────────

class MessagingError(ValueError):
    """Why a message may not be sent; safe to show the account holder."""


def _reminders_granted(user_id: str) -> bool:
    from backend.services import consent_service

    decision = consent_service.current(user_id).get("reminders")
    return bool(decision and decision["granted"])


def deliver(user_id: str, channel: str, kind: str, params: dict[str, Any] | None = None,
            related_reminder_id: str | None = None, *, require_consent: bool = True,
            to: str | None = None) -> dict[str, Any]:
    """
    Send one templated message and record it in communication_messages.

    `to` is for the verification code only (the number being verified); every
    other message goes to the account's verified phone.
    """
    from backend.services.storage_service import storage

    if kind not in TEMPLATES:
        raise MessagingError(f"Unknown message kind '{kind}'.")
    channel = {"whatsapp_ready": "whatsapp"}.get(channel, channel)
    if channel not in {"whatsapp", "sms"}:
        channel = "in_app"            # email, push and voice are not wired
    if require_consent and not _reminders_granted(user_id):
        raise MessagingError("Reminders are switched off in your privacy choices.")

    with SessionLocal() as db:
        user = db.get(User, user_id)
        name = (user.name if user else "") or "there"
        recipient = to or (user.phone if user and user.phone_verified_at else None)
    if channel != "in_app" and not recipient:
        raise MessagingError("Add and verify your mobile number first.")

    text, values = render(kind, {"name": name.split()[0] if name else "there", **(params or {})})
    if channel == "in_app":
        delivery = Delivery("sent", "in_app", f"inapp_{uuid4().hex[:12]}")
    else:
        delivery = provider_for(channel).send(channel, recipient, kind, values, text)

    record = storage.append("communication_messages", {
        "user_id": user_id,
        "channel": channel,
        "direction": "outbound",
        "message_type": kind,
        "recipient": _mask(recipient) if recipient else None,
        # A verification code is never stored, not even in our own records.
        "content": text if kind != "otp" else TEMPLATES["otp"]["text"].format("******"),
        "status": delivery.status,
        "provider": delivery.provider,
        "provider_message_id": delivery.provider_message_id,
        "related_reminder_id": related_reminder_id,
        "risk_level": "low",
        "metadata": {"template": kind, **delivery.detail,
                     "sent_at": datetime.now(timezone.utc).isoformat()},
    })
    return {"sent": delivery.status == "sent", "status": delivery.status, "provider": delivery.provider,
            "message": record}


def _mask(phone: str) -> str:
    return phone[:5] + "*****" + phone[-2:] if len(phone) > 7 else "*****"


# ── Phone verification ──────────────────────────────────────────────────────

OTP_TTL = timedelta(minutes=10)
OTP_MAX_ATTEMPTS = 5


def _otp_hash(user_id: str, phone: str, code: str) -> str:
    key = get_settings().jwt_secret_key.encode()
    return hmac.new(key, f"{user_id}:{phone}:{code}".encode(), hashlib.sha256).hexdigest()


def start_verification(user_id: str, raw_phone: str, channel: str = "sms") -> dict[str, Any]:
    phone = normalise_phone(raw_phone)
    if phone is None:
        raise MessagingError("Enter a 10-digit Indian mobile number.")
    code = f"{secrets.randbelow(10**6):06d}"
    with SessionLocal() as db:
        taken = db.execute(select(User.id).where(User.phone == phone, User.id != user_id)).first()
        if taken:
            # Same message as success would leak which numbers are registered;
            # a clear refusal is kinder and the number is the person's own.
            raise MessagingError("This number is already linked to another account.")
        user = db.get(User, user_id)
        user.phone_pending = phone
        user.phone_otp_hash = _otp_hash(user_id, phone, code)
        user.phone_otp_expires_at = datetime.now(timezone.utc) + OTP_TTL
        user.phone_otp_attempts = 0
        db.commit()
    result = deliver(user_id, channel, "otp", {"code": code}, require_consent=False, to=phone)
    out = {"sent_to": _mask(phone), "status": result["status"], "expires_in_seconds": int(OTP_TTL.total_seconds())}
    settings = get_settings()
    if result["provider"] == "mock" and settings.app_env.strip().lower() == "dev":
        out["dev_code"] = code    # mock mode sends nothing; development only
    return out


def confirm_verification(user_id: str, code: str) -> dict[str, Any]:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        expires = user.phone_otp_expires_at if user else None
        if expires is not None and expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if not user or not user.phone_pending or not user.phone_otp_hash or expires is None \
                or expires < datetime.now(timezone.utc):
            raise MessagingError("The code has expired. Ask for a new one.")
        if user.phone_otp_attempts >= OTP_MAX_ATTEMPTS:
            raise MessagingError("Too many wrong codes. Ask for a new one.")
        user.phone_otp_attempts += 1
        if not hmac.compare_digest(user.phone_otp_hash, _otp_hash(user_id, user.phone_pending, code.strip())):
            db.commit()
            raise MessagingError("That code is not right.")
        user.phone = user.phone_pending
        user.phone_verified_at = datetime.now(timezone.utc)
        user.phone_pending = user.phone_otp_hash = user.phone_otp_expires_at = None
        user.phone_otp_attempts = 0
        db.commit()
        return {"phone": _mask(user.phone), "verified": True}


def remove_phone(user_id: str) -> None:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        user.phone = user.phone_pending = user.phone_otp_hash = None
        user.phone_verified_at = user.phone_otp_expires_at = None
        db.commit()


def phone_view(user_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        return {"phone": _mask(user.phone) if user and user.phone else None,
                "verified": bool(user and user.phone_verified_at),
                "reminders_consent": _reminders_granted(user_id)}


# ── Inbound ─────────────────────────────────────────────────────────────────

#: TRAI and WhatsApp both require that opting out is this easy.
STOP_WORDS = {"stop", "unsubscribe", "cancel", "end", "quit", "stop all", "optout", "opt out",
              "band", "band karo", "bandh", "बंद", "बंद करो", "रोको", "रोकें"}


def is_stop(text: str) -> bool:
    return unicodedata.normalize("NFC", text or "").strip().lower().strip(".! ") in STOP_WORDS


def user_for_phone(raw_phone: str) -> str | None:
    phone = normalise_phone(raw_phone)
    if not phone:
        return None
    with SessionLocal() as db:
        row = db.execute(select(User.id).where(User.phone == phone,
                                               User.phone_verified_at.is_not(None))).first()
        return row[0] if row else None


def verify_meta_signature(raw_body: bytes, header: str | None) -> bool:
    secret = get_settings().whatsapp_app_secret
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


def handle_inbound(user_id: str, channel: str, text: str, provider_message_id: str | None = None) -> dict[str, Any]:
    """A reply from a verified number: STOP first, then the usual intents."""
    from backend.services import audit_service, consent_service
    from backend.services.communication_service import receive_message
    from backend.services.storage_service import storage

    if is_stop(text):
        consent_service.record(user_id, {"reminders": False})
        audit_service.record("consent.opt_out", actor_id=user_id, subject_user_id=user_id,
                             detail={"channel": channel})
        storage.append("communication_messages", {
            "user_id": user_id, "channel": channel, "direction": "inbound", "message_type": "inbound_reply",
            "content": text[:1000], "status": "received", "provider": channel,
            "provider_message_id": provider_message_id, "intent": "opt_out", "risk_level": "low",
        })
        # One confirmation is expected and allowed after an opt-out.
        try:
            deliver(user_id, channel, "opt_out", require_consent=False)
        except MessagingError:
            pass
        return {"intent": "opt_out"}
    return receive_message({"user_id": user_id, "channel": channel, "content": text[:1000],
                            "metadata": {"provider_message_id": provider_message_id}})


def update_status(provider_message_id: str, new_status: str) -> None:
    """Delivery receipts (sent/delivered/read/failed) from the provider."""
    from backend.models.db_models import CommunicationMessage

    with SessionLocal() as db:
        row = db.execute(select(CommunicationMessage).where(
            CommunicationMessage.provider_message_id == provider_message_id)).scalars().first()
        if row is not None:
            row.status = new_status[:24]
            db.commit()
