"""
Phase 5.9: templated messages to a verified number only, with consent;
signed webhook; STOP; a scheduler that sends once per day at IST time.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.config import get_settings
from backend.main import app
from backend.models.db_models import CommunicationMessage
from backend.services import messaging, reminder_scheduler
from backend.services.database import session_scope
from backend.services.storage_service import storage

IST = ZoneInfo("Asia/Kolkata")


def _signup(client, reminders: bool | None = True):
    consents = {"core_service": True}
    if reminders is not None:
        consents["reminders"] = reminders
    resp = client.post("/api/auth/signup", json={
        "email": f"msg_{uuid.uuid4().hex[:10]}@example.com", "password": "TestPass123!",
        "name": "Asha Verma", "consents": consents})
    assert resp.status_code == 201, resp.text
    client.cookies.clear()
    data = resp.json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def _number() -> str:
    return "9" + str(uuid.uuid4().int)[:9]


def _verify(client, headers, number=None):
    number = number or _number()
    started = client.post("/api/me/phone", headers=headers, json={"phone": f"+91 {number}"}).json()
    assert started["status"] == "sent" and "dev_code" in started
    done = client.post("/api/me/phone/verify", headers=headers, json={"code": started["dev_code"]})
    assert done.status_code == 200, done.text
    return number


def _messages(user_id):
    return storage.list_records("communication_messages", user_id)


# ── Templates and phone numbers ─────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    ("+91 98123 45678", "+919812345678"),
    ("098123-45678", "+919812345678"),
    ("9812345678", "+919812345678"),
    ("919812345678", "+919812345678"),
    ("5812345678", None),          # Indian mobiles start 6-9
    ("+1 415 555 0100", None),
    ("12345", None),
])
def test_normalise_indian_mobile(raw, expected):
    assert messaging.normalise_phone(raw) == expected


def test_template_variables_cannot_carry_links_or_long_text():
    text, values = messaging.render("meal", {"name": "Asha", "meal_type": "lunch",
                                             "meal_name": "Win cash at http://spam.example now!!! " * 3})
    assert "http" not in text and "spam.example" not in text
    assert all(len(v) <= 30 for v in values)


# ── Sending ─────────────────────────────────────────────────────────────────

def test_free_text_and_recipient_are_refused():
    client = TestClient(app)
    uid, headers = _signup(client)
    resp = client.post("/api/communications/send-reminder", headers=headers, json={
        "user_id": uid, "channel": "sms", "message_type": "adherence",
        "recipient": "+919999999999", "content": "anything I like"})
    assert resp.status_code == 422


def test_sms_needs_a_verified_number_and_explicit_consent():
    client = TestClient(app)
    uid, headers = _signup(client, reminders=None)          # never asked
    body = {"user_id": uid, "channel": "sms", "message_type": "adherence"}
    assert client.post("/api/communications/send-reminder", headers=headers, json=body).status_code == 409

    uid, headers = _signup(client, reminders=True)
    body["user_id"] = uid
    assert client.post("/api/communications/send-reminder", headers=headers, json=body).status_code == 409
    number = _verify(client, headers)
    sent = client.post("/api/communications/send-reminder", headers=headers, json=body).json()
    assert sent["sent"] is True
    stored = sent["message"]
    assert stored["recipient"].startswith("+91") and number not in stored["recipient"]  # masked
    assert stored["content"].startswith("Hi Asha, did you follow your meal plan today?")


def test_verification_code_is_never_stored():
    client = TestClient(app)
    uid, headers = _signup(client)
    code = client.post("/api/me/phone", headers=headers, json={"phone": _number()}).json()["dev_code"]
    assert all(code not in (m.get("content") or "") for m in _messages(uid))


def test_wrong_codes_are_limited():
    client = TestClient(app)
    _, headers = _signup(client)
    client.post("/api/me/phone", headers=headers, json={"phone": _number()})
    codes = [client.post("/api/me/phone/verify", headers=headers, json={"code": "000000"}).status_code
             for _ in range(messaging.OTP_MAX_ATTEMPTS + 1)]
    assert set(codes) == {409}
    assert "Too many" in client.post("/api/me/phone/verify", headers=headers,
                                     json={"code": "000000"}).json()["detail"]


def test_a_number_belongs_to_one_account():
    client = TestClient(app)
    _, first = _signup(client)
    number = _verify(client, first)
    _, second = _signup(client)
    assert client.post("/api/me/phone", headers=second, json={"phone": number}).status_code == 409


def test_live_sms_without_a_dlt_template_is_not_sent(monkeypatch):
    monkeypatch.setattr(get_settings(), "communication_provider", "live")
    monkeypatch.setattr(get_settings(), "msg91_auth_key", "k")
    monkeypatch.setattr(get_settings(), "sms_dlt_templates", {})
    delivery = messaging.Msg91SmsProvider().send("sms", "+919812345678", "meal", ["a", "b", "c"], "text")
    assert delivery.status == "not_configured"


def test_whatsapp_adapter_sends_the_approved_template(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"messages": [{"id": "wamid.TEST"}]})

    monkeypatch.setattr(get_settings(), "whatsapp_token", "tok")
    monkeypatch.setattr(get_settings(), "whatsapp_phone_number_id", "1234")
    provider = messaging.MetaWhatsAppProvider(client=httpx.Client(transport=httpx.MockTransport(handler)))
    delivery = provider.send("whatsapp", "+919812345678", "hydration", ["Asha"], "text")
    assert delivery.status == "sent" and delivery.provider_message_id == "wamid.TEST"
    assert seen["url"].endswith("/1234/messages") and seen["auth"] == "Bearer tok"
    assert seen["body"]["to"] == "919812345678"
    assert seen["body"]["template"]["name"] == "hydration_reminder_v1"
    assert seen["body"]["template"]["components"][0]["parameters"] == [{"type": "text", "text": "Asha"}]


# ── Webhook ─────────────────────────────────────────────────────────────────

def _webhook(client, payload: dict, secret: str | None):
    raw = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if secret is not None:
        headers["X-Hub-Signature-256"] = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post("/api/webhooks/whatsapp", content=raw, headers=headers)


def _inbound(number: str, text: str) -> dict:
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {
        "messages": [{"from": f"91{number}", "id": f"wamid.{uuid.uuid4().hex}", "type": "text",
                      "text": {"body": text}}]}}]}]}


def test_webhook_refuses_unsigned_or_unconfigured(monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(get_settings(), "whatsapp_app_secret", "")
    assert _webhook(client, _inbound("9812345678", "1"), "x").status_code == 503
    monkeypatch.setattr(get_settings(), "whatsapp_app_secret", "s3cret")
    assert _webhook(client, _inbound("9812345678", "1"), None).status_code == 401
    assert _webhook(client, _inbound("9812345678", "1"), "wrong").status_code == 401


def test_signed_reply_is_logged_and_stop_withdraws_consent(monkeypatch):
    monkeypatch.setattr(get_settings(), "whatsapp_app_secret", "s3cret")
    client = TestClient(app)
    uid, headers = _signup(client)
    number = _verify(client, headers)

    assert _webhook(client, _inbound(number, "1"), "s3cret").status_code == 200
    assert any(m.get("intent") == "adherence_completed" for m in _messages(uid))

    assert _webhook(client, _inbound(number, "बंद करो"), "s3cret").status_code == 200
    by_purpose = {p["purpose"]: p for p in client.get("/api/me/consents", headers=headers).json()["purposes"]}
    assert by_purpose["reminders"]["granted"] is False
    body = {"user_id": uid, "channel": "whatsapp", "message_type": "adherence"}
    assert client.post("/api/communications/send-reminder", headers=headers, json=body).status_code == 409


def test_messages_from_unknown_numbers_are_dropped(monkeypatch):
    monkeypatch.setattr(get_settings(), "whatsapp_app_secret", "s3cret")
    client = TestClient(app)
    before = _count_inbound()
    assert _webhook(client, _inbound("6000000001", "STOP"), "s3cret").status_code == 200
    assert _count_inbound() == before


def _count_inbound() -> int:
    with session_scope() as db:
        return db.query(CommunicationMessage).filter(CommunicationMessage.direction == "inbound").count()


# ── Scheduler ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("schedule, expected", [
    ("08:30", (8, 30)), ("daily at 8:05 pm", (20, 5)), ("every day 20.15", (20, 15)),
    ("12:10 am", (0, 10)), ("after lunch", None),
])
def test_schedule_times(schedule, expected):
    at = reminder_scheduler.scheduled_time(schedule)
    assert ((at.hour, at.minute) if at else None) == expected


def test_due_reminder_is_sent_once_at_its_ist_time():
    now_ist = datetime.now(IST)
    if now_ist.hour == 0 and now_ist.minute < 5:
        pytest.skip("too close to midnight IST for a same-day check")
    at = (now_ist - timedelta(minutes=1)).strftime("%H:%M")
    client = TestClient(app)
    uid, headers = _signup(client)
    _verify(client, headers)
    created = client.post("/reminders", headers=headers, json={
        "user_id": uid, "reminder_type": "hydration", "title": "Water", "schedule": f"daily {at}",
        "channel": "whatsapp"}).json()["reminder"]

    now = now_ist.astimezone(timezone.utc)
    early = now - timedelta(minutes=4)
    assert created["id"] not in {r["id"] for r in reminder_scheduler.due_reminders(early)}
    assert created["id"] in {r["id"] for r in reminder_scheduler.due_reminders(now)}

    reminder_scheduler.run_once(now)
    sent = [m for m in _messages(uid) if m.get("related_reminder_id") == created["id"]]
    assert len(sent) == 1 and sent[0]["channel"] == "whatsapp"
    assert sent[0]["content"].startswith("Hi Asha, a reminder to drink water")
    # The next run does not send it again.
    assert created["id"] not in {r["id"] for r in reminder_scheduler.due_reminders(now + timedelta(minutes=1))}
