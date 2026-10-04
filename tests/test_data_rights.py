"""
Phase 5.2 / 5.3: consent, export, erasure, password change, minors.
"""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from backend.main import app
from backend.services import llm_service
from backend.services.storage_service import storage


def _signup(client: TestClient, consents: dict | None = None):
    email = f"rights_{uuid.uuid4().hex[:10]}@example.com"
    body = {"email": email, "password": "TestPass123!", "name": "Rights User"}
    if consents is not None:
        body["consents"] = consents
    resp = client.post("/api/auth/signup", json=body)
    assert resp.status_code == 201, resp.text
    client.cookies.clear()
    data = resp.json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def test_signup_records_itemised_consent():
    client = TestClient(app)
    _, headers = _signup(client, {"core_service": True, "ai_processing": True, "research": False})
    view = client.get("/api/me/consents", headers=headers).json()
    by_purpose = {p["purpose"]: p for p in view["purposes"]}
    assert by_purpose["ai_processing"]["granted"] is True
    assert by_purpose["research"]["granted"] is False
    assert view["needs_consent"] is False


def test_accounts_without_consent_are_asked():
    client = TestClient(app)
    _, headers = _signup(client)
    assert client.get("/api/me/consents", headers=headers).json()["needs_consent"] is True


def test_withdrawing_ai_consent_stops_model_calls_but_not_emergencies(monkeypatch):
    called = []

    async def model(*args, **kwargs):
        called.append(True)
        return "model answer"

    monkeypatch.setattr(llm_service, "generate", model)
    client = TestClient(app)
    user_id, headers = _signup(client, {"core_service": True, "ai_processing": True})
    client.put("/api/me/consents", headers=headers, json={"decisions": {"ai_processing": False}})

    answer = client.post("/chat", headers=headers, json={"user_id": user_id, "message": "what is ragi"}).json()
    assert "switched off" in answer["answer"] and not called
    emergency = client.post("/chat", headers=headers, json={"user_id": user_id, "message": "I have chest pain"}).json()
    assert emergency["red_flag"]["category"] == "cardiac"


def test_core_service_cannot_be_refused_while_keeping_the_account():
    client = TestClient(app)
    _, headers = _signup(client, {"core_service": True})
    resp = client.put("/api/me/consents", headers=headers, json={"decisions": {"core_service": False}})
    assert resp.status_code == 409


def test_export_contains_my_data():
    client = TestClient(app)
    user_id, headers = _signup(client, {"core_service": True})
    storage.append("chat_messages", {"user_id": user_id, "role": "user", "content": "export-me"})
    export = client.get("/api/me/export", headers=headers).json()
    assert export["account"]["id"] == user_id
    assert any(m["content"] == "export-me" for m in export["chat_messages"])
    assert export["consents"]["core_service"]["granted"] is True


def test_delete_erases_every_row_and_the_session():
    client = TestClient(app)
    user_id, headers = _signup(client, {"core_service": True})
    storage.append("chat_messages", {"user_id": user_id, "role": "user", "content": "x"})
    storage.append("adherence_logs", {"user_id": user_id, "date": "2026-10-04", "meal_type": "lunch",
                                      "status": "completed"})
    wrong = client.request("DELETE", "/api/me", headers=headers,
                           json={"confirm": "DELETE", "password": "nope"})
    assert wrong.status_code == 403
    done = client.request("DELETE", "/api/me", headers=headers,
                          json={"confirm": "DELETE", "password": "TestPass123!"})
    assert done.status_code == 200
    assert storage.list_records("chat_messages", user_id) == []
    assert storage.list_records("adherence_logs", user_id) == []
    assert client.get("/api/me/consents", headers=headers).status_code == 401


def test_password_change_signs_out_every_session():
    import time
    client = TestClient(app)
    _, headers = _signup(client)
    time.sleep(1.1)  # tokens carry whole-second iat
    resp = client.post("/api/me/password", headers=headers,
                       json={"current_password": "TestPass123!", "new_password": "NewPass456!"})
    assert resp.status_code == 200
    assert client.get("/api/me/consents", headers=headers).status_code == 401


def test_minor_profile_needs_guardian_consent():
    client = TestClient(app)
    _, headers = _signup(client, {"core_service": True})
    profile = {"age": 15, "gender": "female", "height_cm": 155, "weight_kg": 45,
               "activity_level": "lightly_active"}
    blocked = client.put("/api/profile", headers=headers, json={"health_profile": profile})
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "guardian_consent_required"
    client.put("/api/me/consents", headers=headers, json={"decisions": {"guardian_consent": True}})
    assert client.put("/api/profile", headers=headers, json={"health_profile": profile}).status_code == 200


def test_deactivated_account_token_is_refused():
    from backend.models.db_models import User
    from backend.services.database import SessionLocal
    client = TestClient(app)
    user_id, headers = _signup(client)
    with SessionLocal() as db:
        db.get(User, user_id).is_active = False
        db.commit()
    assert client.get("/api/profile", headers=headers).status_code == 401


def test_old_chat_is_purged_by_retention(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from backend.models.db_models import ChatMessage
    from backend.services.database import SessionLocal
    from backend.services.retention import purge_expired

    with SessionLocal() as db:
        db.add(ChatMessage(user_id="retention-user", role="user", content="old",
                           created_at=datetime.now(timezone.utc) - timedelta(days=400)))
        db.add(ChatMessage(user_id="retention-user", role="user", content="new"))
        db.commit()
    monkeypatch.setenv("CHAT_RETENTION_DAYS", "365")
    purge_expired()
    left = [m["content"] for m in storage.list_records("chat_messages", "retention-user")]
    assert left == ["new"]


def test_logins_are_audited():
    from backend.services.audit_service import events_for
    client = TestClient(app)
    email = f"audit_{uuid.uuid4().hex[:8]}@example.com"
    user_id = client.post("/api/auth/signup", json={"email": email, "password": "TestPass123!",
                                                    "name": "Audit"}).json()["user"]["id"]
    client.post("/api/auth/login", json={"email": email, "password": "TestPass123!"})
    assert any(e["action"] == "auth.login" for e in events_for(user_id))
