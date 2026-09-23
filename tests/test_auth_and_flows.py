"""
tests/test_auth_and_flows.py
============================

Integration and unit tests for:
1. User Registration, Password Hashing, Login, JWT Token generation and verification
2. Route protection and /api/auth/me
3. Onboarding completion status
4. Goal-adjusted Nutrition Target calculation (Weight loss deficit, Muscle gain surplus)
5. Asian-Indian BMI classification transparency
6. Tenant data isolation
7. AI Coach fallback behavior (clean user-friendly message, no generic medical baseline)
"""
from __future__ import annotations

import sys
import uuid
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.main import app
from backend.services.auth_service import hash_password, verify_password, create_access_token, decode_access_token
from backend.services.nutrition_service import compute_baseline_nutrients
from backend.models.request_models import HealthProfile, FitnessGoal


@pytest.fixture
def client():
    return TestClient(app)


def test_password_hashing_and_jwt():
    raw_password = "SecretPassword123"
    hashed = hash_password(raw_password)
    assert hashed != raw_password
    assert verify_password(raw_password, hashed) is True
    assert verify_password("WrongPassword", hashed) is False

    # JWT Token
    token = create_access_token({"sub": "user-test-123", "email": "user@example.com"})
    payload = decode_access_token(token)
    assert payload is not None
    assert payload.get("sub") == "user-test-123"
    assert payload.get("email") == "user@example.com"


def test_user_signup_login_and_me(client):
    unique_email = f"user_{uuid.uuid4().hex[:8]}@example.com"
    password = "MySecurePassword456"
    name = "Rohan Sharma"

    # 1. Signup
    signup_resp = client.post("/api/auth/signup", json={
        "email": unique_email,
        "password": password,
        "name": name,
    })
    assert signup_resp.status_code in (200, 201), signup_resp.text
    signup_data = signup_resp.json()
    assert signup_data["user"]["email"] == unique_email
    assert signup_data["user"]["name"] == name
    assert "access_token" in signup_data
    token = signup_data["access_token"]
    assert signup_data["user"]["onboarding_completed"] is False

    # 2. Duplicate signup fails
    dup_resp = client.post("/api/auth/signup", json={
        "email": unique_email,
        "password": password,
        "name": name,
    })
    assert dup_resp.status_code in (400, 409)

    # 3. Login success
    login_resp = client.post("/api/auth/login", json={
        "email": unique_email,
        "password": password,
    })
    assert login_resp.status_code == 200
    login_data = login_resp.json()
    assert login_data["access_token"] is not None

    # 4. Login wrong password fails
    wrong_login = client.post("/api/auth/login", json={
        "email": unique_email,
        "password": "WrongPassword",
    })
    assert wrong_login.status_code == 401

    # 5. Access /api/auth/me with Bearer token
    me_resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_resp.status_code == 200
    me_data = me_resp.json()
    assert me_data["email"] == unique_email
    assert me_data["name"] == name

    # 6. Complete onboarding
    complete_resp = client.post(
        "/api/auth/complete-onboarding",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert complete_resp.status_code == 200
    assert complete_resp.json()["onboarding_completed"] is True


def test_goal_adjusted_targets_and_asian_indian_bmi():
    # Base user: 28yo male, 175cm, 75kg
    # BMI = 75 / (1.75^2) = 24.49 -> Overweight by Asian-Indian criteria (23.0 - 24.9)
    profile_base = HealthProfile(
        age=28,
        gender="male",
        height_cm=175,
        weight_kg=75,
        activity_level="moderately_active",
        goal=FitnessGoal.maintain_weight,
    )
    res_maintain = compute_baseline_nutrients(profile_base)
    assert res_maintain["bmi"] == pytest.approx(24.49, 0.1)
    bmi_info = res_maintain["bmi_classification"]
    assert bmi_info["asian_indian_category"] == "Overweight"
    assert bmi_info["who_international_category"] == "Healthy"
    assert "explanation" in bmi_info
    maintain_cals = res_maintain["daily_targets"]["calories"]

    # Weight loss test -> Deficit of ~400-500 kcal
    profile_loss = HealthProfile(
        age=28,
        gender="male",
        height_cm=175,
        weight_kg=75,
        activity_level="moderately_active",
        goal=FitnessGoal.lose_weight,
    )
    res_loss = compute_baseline_nutrients(profile_loss)
    loss_cals = res_loss["daily_targets"]["calories"]
    assert loss_cals < maintain_cals
    assert maintain_cals - loss_cals == pytest.approx(450, abs=100)

    # Muscle gain test -> Surplus
    profile_gain = HealthProfile(
        age=28,
        gender="male",
        height_cm=175,
        weight_kg=75,
        activity_level="moderately_active",
        goal=FitnessGoal.gain_muscle,
    )
    res_gain = compute_baseline_nutrients(profile_gain)
    gain_cals = res_gain["daily_targets"]["calories"]
    assert gain_cals > maintain_cals
    assert res_gain["daily_targets"]["protein_g"] >= res_maintain["daily_targets"]["protein_g"]


def test_chat_fallback_is_clean_and_not_generic_baseline(client, auth_user):
    user_id, headers = auth_user(client)
    chat_payload = {
        "user_id": user_id,
        "message": "why is my current target so high?",
        "preferred_language": "en"
    }
    resp = client.post("/chat", json=chat_payload, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    reply = data.get("reply", "")
    
    assert "I could not reach the AI model, so here is a safe baseline" not in reply
    assert "here is a safe baseline" not in reply

    if "AI Coach is temporarily unavailable" in reply:
        assert reply == "AI Coach is temporarily unavailable. Please try again in a moment."


def test_tenant_data_isolation(client, auth_user):
    """
    Two authenticated users must not see each other's logs.

    The previous version of this test posted both records with no credentials
    and then read them back by user_id. It only ever proved that a WHERE clause
    works — it would have passed unchanged while any anonymous caller could read
    or write either record. Both users are now real accounts with real tokens,
    and the cross-tenant read is asserted to be refused.
    """
    user_a_id, headers_a = auth_user(client)
    user_b_id, headers_b = auth_user(client)

    res_a = client.post("/adherence", headers=headers_a, json={
        "user_id": user_a_id,
        "date": "2026-09-12",
        "meal_type": "lunch",
        "meal_name": "Dal and Roti",
        "status": "completed",
        "calories": 450,
        "protein_g": 18,
    })
    assert res_a.status_code == 200

    res_b = client.post("/adherence", headers=headers_b, json={
        "user_id": user_b_id,
        "date": "2026-09-12",
        "meal_type": "dinner",
        "meal_name": "Paneer Bhurji",
        "status": "completed",
        "calories": 350,
        "protein_g": 22,
    })
    assert res_b.status_code == 200

    items_a = client.get(f"/adherence/{user_a_id}", headers=headers_a).json()["items"]
    assert [item["meal_name"] for item in items_a] == ["Dal and Roti"]

    items_b = client.get(f"/adherence/{user_b_id}", headers=headers_b).json()["items"]
    assert [item["meal_name"] for item in items_b] == ["Paneer Bhurji"]

    # The part the old test never checked.
    assert client.get(f"/adherence/{user_b_id}", headers=headers_a).status_code == 403
    assert client.get(f"/adherence/{user_a_id}", headers=headers_b).status_code == 403
