"""
tests/test_authorization.py
===========================

Regression tests for the authentication and authorization audit (item 1).

Every test here fails against the pre-fix code, where 36 of 55 routes accepted an
unsigned client-supplied `X-User-Id` header — or nothing at all — as proof of
identity. The concrete defects reproduced below were:

  * GET  /chat/history/{user_id}       leaked another user's clinical chat
  * GET  /api/clinic/overview          leaked the whole patient roster
  * POST /adherence                    wrote into another user's record
  * POST /api/demo/activate            minted a valid JWT for any user id
"""
from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.main import app
from backend.services.auth_service import decode_access_token

#: Routes that are deliberately reachable without a token.
PUBLIC_PATHS = {
    "/health",
    "/api",
    "/docs",
    "/docs/oauth2-redirect",
    "/redoc",
    "/openapi.json",
    "/api/auth/signup",
    "/api/auth/login",
    "/api/demo/personas",
    "/api/demo/activate",   # throwaway demo accounts only — see test_demo_activate_*
    "/api/demo/status",
    # Called by Meta, so no token: authenticated by its HMAC signature instead
    # (tests/test_messaging.py::test_webhook_refuses_unsigned_or_unconfigured).
    "/api/webhooks/whatsapp",
}


@pytest.fixture
def client():
    return TestClient(app)


def _new_user(client: TestClient) -> tuple[str, dict]:
    """
    Register a user, returning (user_id, auth headers).

    The signup response now also sets the HttpOnly session cookie the browser
    client authenticates with (audit item 18). TestClient keeps cookies between
    requests, so it is cleared here: these tests are about what a *header*
    proves, and a lingering cookie would authenticate the requests that are
    supposed to arrive with no credential at all — turning every negative test
    in this file green for the wrong reason.
    """
    email = f"authtest_{uuid.uuid4().hex[:10]}@example.com"
    resp = client.post(
        "/api/auth/signup",
        json={"email": email, "password": "TestPass123!", "name": "Auth Test"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    client.cookies.clear()
    return body["user"]["id"], {"Authorization": f"Bearer {body['access_token']}"}


# ── Authentication ───────────────────────────────────────────────────────────

def test_every_user_scoped_route_requires_a_token(client):
    """No user-scoped route may respond without authentication."""
    unprotected: list[str] = []

    for route in app.routes:
        methods = getattr(route, "methods", set()) - {"HEAD", "OPTIONS"}
        path = getattr(route, "path", "")
        if not methods or path in PUBLIC_PATHS:
            continue
        # Substitute something harmless for path parameters.
        concrete = path
        for param in ("{user_id}", "{job_id}", "{reminder_id}"):
            concrete = concrete.replace(param, "someone-elses-id")
        if "{" in concrete:
            continue

        for method in methods:
            response = client.request(method, concrete, json={})
            # 401 is the goal. 422 is acceptable only when it comes from the
            # body schema *after* auth passed — which cannot happen unauth'd,
            # so treat anything that is not 401/403/404/405 as a leak.
            if response.status_code not in (401, 403, 404, 405):
                unprotected.append(f"{method} {concrete} -> {response.status_code}")

    assert not unprotected, "routes reachable without a token:\n  " + "\n  ".join(unprotected)


def test_unsigned_x_user_id_header_is_not_a_credential(client):
    """The old `X-User-Id` fallback must no longer authenticate anybody."""
    victim_id, _ = _new_user(client)
    resp = client.get(f"/chat/history/{victim_id}", headers={"X-User-Id": victim_id})
    assert resp.status_code == 401


def test_forged_token_is_rejected(client):
    victim_id, _ = _new_user(client)
    forged = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJhbnlvbmUifQ.not-a-signature"
    resp = client.get(f"/chat/history/{victim_id}", headers={"Authorization": f"Bearer {forged}"})
    assert resp.status_code == 401


# ── Authorization (the IDOR) ─────────────────────────────────────────────────

def test_cannot_read_another_users_chat_history(client):
    victim_id, _ = _new_user(client)
    _, attacker_headers = _new_user(client)

    resp = client.get(f"/chat/history/{victim_id}", headers=attacker_headers)
    assert resp.status_code == 403


def test_cannot_read_another_users_adherence(client):
    victim_id, victim_headers = _new_user(client)
    _, attacker_headers = _new_user(client)

    saved = client.post(
        "/adherence",
        json={
            "user_id": victim_id,
            "date": "2026-09-23",
            "meal_type": "lunch",
            "meal_name": "Dal and Roti",
            "status": "completed",
        },
        headers=victim_headers,
    )
    assert saved.status_code == 200

    assert client.get(f"/adherence/{victim_id}", headers=attacker_headers).status_code == 403


def test_cannot_write_into_another_users_record(client):
    victim_id, victim_headers = _new_user(client)
    _, attacker_headers = _new_user(client)

    resp = client.post(
        "/adherence",
        json={
            "user_id": victim_id,
            "date": "2026-09-23",
            "meal_type": "lunch",
            "meal_name": "INJECTED BY ATTACKER",
            "status": "completed",
            "calories": 9999,
        },
        headers=attacker_headers,
    )
    assert resp.status_code == 403

    own = client.get(f"/adherence/{victim_id}", headers=victim_headers).json()
    names = [item["meal_name"] for item in own["items"]]
    assert "INJECTED BY ATTACKER" not in names


def test_cannot_read_another_users_feedback_or_reminders(client):
    victim_id, _ = _new_user(client)
    _, attacker_headers = _new_user(client)

    for path in (f"/feedback/{victim_id}", f"/reminders/{victim_id}",
                 f"/api/communications/history/{victim_id}"):
        assert client.get(path, headers=attacker_headers).status_code == 403, path


# ── Cross-patient views require a clinician role ─────────────────────────────

def test_patient_cannot_read_the_clinic_roster(client):
    _, patient_headers = _new_user(client)
    assert client.get("/api/clinic/overview", headers=patient_headers).status_code == 403
    assert client.get("/api/observability/snapshot", headers=patient_headers).status_code == 403


def test_patient_cannot_read_another_patients_clinic_dashboard(client):
    victim_id, _ = _new_user(client)
    _, patient_headers = _new_user(client)
    resp = client.get(f"/api/clinic/patient/{victim_id}", headers=patient_headers)
    assert resp.status_code == 403


def test_clinician_can_read_the_clinic_roster(client):
    from backend.models.db_models import User
    from backend.services.database import session_scope

    clinician_id, clinician_headers = _new_user(client)
    with session_scope() as db:
        clinician = db.get(User, clinician_id)
        clinician.role = "clinician"
        clinician.registration_verified = True  # Phase 5.4: the role needs a checked registration

    assert client.get("/api/clinic/overview", headers=clinician_headers).status_code == 200


# ── Demo persona activation must not mint arbitrary tokens ───────────────────

def test_demo_activate_cannot_mint_a_token_for_an_arbitrary_user(client):
    """
    The pre-fix endpoint passed a caller-supplied `user_id` straight through to
    create_access_token as the subject — unauthenticated account takeover.
    """
    victim_id, _ = _new_user(client)

    resp = client.post("/api/demo/activate", json={"persona_key": "rahul", "user_id": victim_id})
    if resp.status_code == 404:
        pytest.skip("demo personas disabled on this deployment")
    assert resp.status_code == 200

    subject = decode_access_token(resp.json()["access_token"])["sub"]
    assert subject != victim_id, "demo activation minted a token for another account"
