"""
Phase 4.1: the profile survives a reload, and targets are never stored.
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from backend.main import app

HEALTH = {"age": 32, "gender": "female", "height_cm": 158, "weight_kg": 60,
          "activity_level": "lightly_active", "diseases": ["PCOS"]}


def test_profile_round_trip_with_recomputed_targets(auth_user):
    client = TestClient(app)
    _, headers = auth_user(client)
    empty = client.get("/api/profile", headers=headers).json()
    assert empty["complete"] is False and empty["nutrients"] is None

    put = client.put("/api/profile", headers=headers, json={
        "health_profile": HEALTH,
        "preference_profile": {"dietary_preference": "jain", "regional_cuisine": "Gujarati"},
    })
    assert put.status_code == 200
    body = client.get("/api/profile", headers=headers).json()
    assert body["complete"] is True
    assert body["health_profile"]["diseases"] == ["PCOS"]
    assert body["preference_profile"]["dietary_preference"] == "jain"
    assert body["nutrients"]["daily_targets"]["calories"] > 1200
    assert body["health_profile"]["bmr_equation"] == "icmr_nin_who_fao_unu"


def test_an_implausible_profile_is_rejected(auth_user):
    client = TestClient(app)
    _, headers = auth_user(client)
    resp = client.put("/api/profile", headers=headers,
                      json={"health_profile": {**HEALTH, "weight_kg": 300, "height_cm": 100}})
    assert resp.status_code == 422


def test_profile_requires_a_login():
    assert TestClient(app).get("/api/profile").status_code == 401


def test_me_reports_the_role_so_clinic_tools_can_be_hidden(auth_user):
    client = TestClient(app)
    _, headers = auth_user(client)
    assert client.get("/api/auth/me", headers=headers).json()["role"] == "patient"
