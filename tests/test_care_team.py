"""
Phase 5.4: a clinician sees only verified, consented care-team patients.

These tests build state through the HTTP API and set roles directly in the
database; none of them call services/care_team.py to decide the expected
answer.
"""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from backend.main import app
from backend.models.db_models import AuditEvent, User
from backend.services.database import session_scope
from backend.services.storage_service import storage


def _signup(client: TestClient, consents: dict | None = None):
    email = f"care_{uuid.uuid4().hex[:10]}@example.com"
    body = {"email": email, "password": "TestPass123!", "name": "Care User"}
    if consents is not None:
        body["consents"] = consents
    resp = client.post("/api/auth/signup", json=body)
    assert resp.status_code == 201, resp.text
    client.cookies.clear()
    data = resp.json()
    return data["user"]["id"], email, {"Authorization": f"Bearer {data['access_token']}"}


def _set(user_id: str, **fields):
    with session_scope() as db:
        user = db.get(User, user_id)
        for key, value in fields.items():
            setattr(user, key, value)


def _verified_clinician(client):
    uid, email, headers = _signup(client, {"core_service": True})
    _set(uid, role="clinician", registration_number="MMC-12345",
         registration_council="Maharashtra Medical Council (doctor)", registration_verified=True)
    return uid, email, headers


def _patient(client, sharing: bool | None = True):
    consents = {"core_service": True}
    if sharing is not None:
        consents["clinician_sharing"] = sharing
    uid, _, headers = _signup(client, consents)
    # Something for the dashboard to show.
    storage.append("communication_messages", {"user_id": uid, "channel": "in_app", "direction": "inbound",
                                              "content": "hello", "risk_level": "low"})
    return uid, headers


def test_unverified_clinician_role_is_refused():
    client = TestClient(app)
    uid, _, headers = _signup(client, {"core_service": True})
    _set(uid, role="clinician")  # role set, registration never checked
    assert client.get("/api/clinic/overview", headers=headers).status_code == 403
    assert client.get("/api/observability/snapshot", headers=headers).status_code == 403


def test_clinician_sees_only_linked_consenting_patients():
    client = TestClient(app)
    _, clin_email, clin_headers = _verified_clinician(client)
    mine, mine_headers = _patient(client)
    stranger, _ = _patient(client)

    assert client.post("/api/care/team", headers=mine_headers,
                       json={"clinician_email": clin_email}).status_code == 200

    roster = client.get("/api/clinic/overview", headers=clin_headers).json()
    ids = {p["user_id"] for p in roster["patients"]}
    assert ids == {mine}
    # Naming a stranger explicitly does not widen the roster.
    named = client.get("/api/clinic/overview", headers=clin_headers,
                       params={"user_ids": [mine, stranger]}).json()
    assert {p["user_id"] for p in named["patients"]} == {mine}
    assert client.get(f"/api/clinic/patient/{mine}", headers=clin_headers).status_code == 200
    assert client.get(f"/api/clinic/patient/{stranger}", headers=clin_headers).status_code == 403
    assert client.get("/api/observability/snapshot", headers=clin_headers,
                      params={"user_id": stranger}).status_code == 403
    snap = client.get("/api/observability/snapshot", headers=clin_headers).json()
    assert snap["scope"] == "care_team" and snap["kpis"]["total_messages"] == 1


def test_link_needs_explicit_sharing_consent():
    client = TestClient(app)
    _, clin_email, _ = _verified_clinician(client)
    _, never_asked = _patient(client, sharing=None)
    _, refused = _patient(client, sharing=False)
    for headers in (never_asked, refused):
        resp = client.post("/api/care/team", headers=headers, json={"clinician_email": clin_email})
        assert resp.status_code == 409


def test_cannot_link_to_an_unverified_clinician():
    client = TestClient(app)
    uid, email, _ = _signup(client, {"core_service": True})
    _set(uid, role="clinician")
    _, patient_headers = _patient(client)
    assert client.post("/api/care/team", headers=patient_headers,
                       json={"clinician_email": email}).status_code == 409


def test_withdrawing_sharing_consent_cuts_access_immediately():
    client = TestClient(app)
    _, clin_email, clin_headers = _verified_clinician(client)
    pid, p_headers = _patient(client)
    client.post("/api/care/team", headers=p_headers, json={"clinician_email": clin_email})
    assert client.get(f"/api/clinic/patient/{pid}", headers=clin_headers).status_code == 200

    client.put("/api/me/consents", headers=p_headers, json={"decisions": {"clinician_sharing": False}})
    assert client.get(f"/api/clinic/patient/{pid}", headers=clin_headers).status_code == 403
    assert client.get("/api/clinic/overview", headers=clin_headers).json()["patient_count"] == 0


def test_patient_can_remove_a_clinician():
    client = TestClient(app)
    clin_id, clin_email, clin_headers = _verified_clinician(client)
    pid, p_headers = _patient(client)
    client.post("/api/care/team", headers=p_headers, json={"clinician_email": clin_email})
    assert [m["clinician_id"] for m in client.get("/api/care/team", headers=p_headers).json()["members"]] == [clin_id]
    assert client.delete(f"/api/care/team/{clin_id}", headers=p_headers).status_code == 200
    assert client.get(f"/api/clinic/patient/{pid}", headers=clin_headers).status_code == 403


def test_clinician_reads_are_audited():
    client = TestClient(app)
    clin_id, clin_email, clin_headers = _verified_clinician(client)
    pid, p_headers = _patient(client)
    client.post("/api/care/team", headers=p_headers, json={"clinician_email": clin_email})
    client.get(f"/api/clinic/patient/{pid}", headers=clin_headers)
    with session_scope() as db:
        actions = [e.action for e in db.query(AuditEvent).filter(AuditEvent.actor_id == clin_id)]
    assert "clinician.read_patient" in actions


def test_application_then_admin_verification_grants_the_role():
    client = TestClient(app)
    applicant, _, a_headers = _signup(client, {"core_service": True})
    admin_id, _, admin_headers = _signup(client, {"core_service": True})
    _set(admin_id, role="admin")

    applied = client.post("/api/clinicians/apply", headers=a_headers, json={
        "profession": "dietitian", "registration_number": "IDA/RD/0042",
        "registration_council": "Indian Dietetic Association"}).json()
    assert applied["status"] == "pending"
    assert client.get("/api/clinic/overview", headers=a_headers).status_code == 403
    # Only an admin may list or decide applications.
    assert client.get("/api/clinicians/pending", headers=a_headers).status_code == 403
    assert client.post(f"/api/clinicians/{applicant}/verify", headers=a_headers,
                       json={"approve": True}).status_code == 403

    pending = client.get("/api/clinicians/pending", headers=admin_headers).json()["items"]
    assert applicant in {p["user_id"] for p in pending}
    assert client.post(f"/api/clinicians/{applicant}/verify", headers=admin_headers,
                       json={"approve": True}).json()["status"] == "verified"
    assert client.get("/api/clinic/overview", headers=a_headers).status_code == 200

    # Changing the registration puts it back to pending and removes the role.
    client.post("/api/clinicians/apply", headers=a_headers, json={
        "profession": "dietitian", "registration_number": "IDA/RD/0043",
        "registration_council": "Indian Dietetic Association"})
    assert client.get("/api/clinic/overview", headers=a_headers).status_code == 403
