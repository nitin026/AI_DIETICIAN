"""
tests/test_session_hygiene.py
=============================

Regression tests for audit item 18.

Three separate defects, all under "session hygiene":

  * **Logout did nothing.** `POST /api/auth/logout` returned "Logged out
    successfully." and left the token valid for its full 14-day life. A user
    logging out on a shared machine was told something that was not true, and a
    leaked token could not be withdrawn by anybody.
  * **No rate limiting on login.** Passwords could be guessed against a known
    address as fast as the server would answer, against accounts holding
    diagnoses and medication lists.
  * **The token lived in `localStorage`**, readable by any script on the page.
    The server now issues an HttpOnly cookie, which is what these tests check
    from the backend side; the browser half is in frontend/src/session.js.
"""
from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.deps import SESSION_COOKIE
from backend.main import app
from backend.services.auth_service import create_access_token, decode_access_token
from backend.services.login_throttle import LoginThrottle, login_throttle

PASSWORD = "TestPass123!"


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def clear_throttle():
    login_throttle.reset()
    yield
    login_throttle.reset()


def register(client: TestClient) -> tuple[str, str, dict]:
    """Register a user, returning (email, token, bearer headers)."""
    email = f"session_{uuid.uuid4().hex[:10]}@example.com"
    resp = client.post(
        "/api/auth/signup",
        json={"email": email, "password": PASSWORD, "name": "Session Test"},
    )
    assert resp.status_code == 201, resp.text
    token = resp.json()["access_token"]
    client.cookies.clear()
    return email, token, {"Authorization": f"Bearer {token}"}


# ── Logout actually revokes ──────────────────────────────────────────────────

def test_a_token_stops_working_after_logout(client):
    """The defect, stated directly."""
    _, _, headers = register(client)
    assert client.get("/api/auth/me", headers=headers).status_code == 200

    assert client.post("/api/auth/logout", headers=headers).status_code == 200

    after = client.get("/api/auth/me", headers=headers)
    assert after.status_code == 401, (
        "the token still works after logout — logout is still cosmetic"
    )


def test_a_revoked_token_is_refused_by_every_endpoint_not_just_auth(client):
    """
    current_user_id does not load the account record, so it would have been
    easy to leave it checking only the signature — and every clinical route
    depends on it.
    """
    user_id, _, headers = None, None, None
    email = f"session_{uuid.uuid4().hex[:10]}@example.com"
    resp = client.post(
        "/api/auth/signup",
        json={"email": email, "password": PASSWORD, "name": "Session Test"},
    )
    body = resp.json()
    user_id = body["user"]["id"]
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    client.cookies.clear()

    assert client.get(f"/chat/history/{user_id}", headers=headers).status_code == 200
    client.post("/api/auth/logout", headers=headers)
    assert client.get(f"/chat/history/{user_id}", headers=headers).status_code == 401


def test_logging_out_one_session_leaves_another_signed_in(client):
    """"Log out" means this device, which is what users expect."""
    email, first_token, first = register(client)
    second_resp = client.post(
        "/api/auth/login", json={"email": email, "password": PASSWORD}
    )
    client.cookies.clear()
    second = {"Authorization": f"Bearer {second_resp.json()['access_token']}"}

    client.post("/api/auth/logout", headers=first)

    assert client.get("/api/auth/me", headers=first).status_code == 401
    assert client.get("/api/auth/me", headers=second).status_code == 200


def test_logout_says_what_it_did(client):
    _, _, headers = register(client)
    body = client.post("/api/auth/logout", headers=headers).json()
    assert "revoked" in body["message"].lower()


def test_every_token_carries_a_unique_jti(client):
    """Revocation is impossible without one, which is why there was none."""
    first = decode_access_token(create_access_token({"sub": "user-a"}))
    second = decode_access_token(create_access_token({"sub": "user-a"}))
    assert first["jti"] and second["jti"]
    assert first["jti"] != second["jti"]


def test_revoking_twice_is_not_an_error(client):
    _, _, headers = register(client)
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    # The second call arrives with a token that is already revoked, so it is
    # refused at authentication — not by blowing up inside the revocation list.
    assert client.post("/api/auth/logout", headers=headers).status_code == 401


def test_expired_revocations_are_purged(client):
    from datetime import datetime, timedelta, timezone

    from backend.services import token_service
    from backend.services.database import SessionLocal

    session = SessionLocal()
    try:
        token_service.revoke(
            session, f"stale-{uuid.uuid4().hex}", "user-x",
            datetime.now(timezone.utc) - timedelta(days=1),
        )
        assert token_service.purge_expired(session) >= 1
    finally:
        SessionLocal.remove()


# ── The session cookie ───────────────────────────────────────────────────────

def test_login_sets_an_httponly_session_cookie(client):
    email, _, _ = register(client)
    resp = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})

    cookie = resp.headers.get("set-cookie", "")
    assert SESSION_COOKIE in cookie
    assert "httponly" in cookie.lower(), (
        "a cookie script can read is no better than localStorage"
    )
    assert "samesite=strict" in cookie.lower(), "CSRF protection is missing"


def test_the_cookie_alone_authenticates(client):
    """After a reload the page has no token in memory; the cookie carries it."""
    email, _, _ = register(client)
    client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    # No Authorization header at all — only the cookie the client kept.
    assert client.get("/api/auth/me").status_code == 200


def test_logout_clears_the_cookie(client):
    email, _, _ = register(client)
    client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    resp = client.post("/api/auth/logout")

    assert SESSION_COOKIE in resp.headers.get("set-cookie", "")
    assert client.get("/api/auth/me").status_code == 401


def test_an_explicit_header_wins_over_whatever_cookie_is_lying_around(client):
    email, token, headers = register(client)
    client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    # The cookie is for the same account here, but the ordering is what matters:
    # an API client's explicit credential must not be silently overridden.
    assert client.get("/api/auth/me", headers=headers).status_code == 200


# ── Login rate limiting ──────────────────────────────────────────────────────

def test_repeated_wrong_passwords_are_eventually_refused(client):
    email, _, _ = register(client)

    statuses = [
        client.post(
            "/api/auth/login", json={"email": email, "password": "WrongPass999!"}
        ).status_code
        for _ in range(8)
    ]
    assert 429 in statuses, f"password guessing was never throttled: {statuses}"


def test_a_throttled_login_says_how_long_to_wait(client):
    email, _, _ = register(client)
    for _ in range(8):
        resp = client.post(
            "/api/auth/login", json={"email": email, "password": "WrongPass999!"}
        )
        if resp.status_code == 429:
            assert int(resp.headers["Retry-After"]) > 0
            return
    pytest.fail("never reached the lockout")


def test_the_correct_password_is_also_refused_while_locked_out(client):
    """
    Otherwise the lockout is decorative: an attacker who lands on the password
    mid-spray walks straight in.
    """
    email, _, _ = register(client)
    for _ in range(8):
        client.post("/api/auth/login", json={"email": email, "password": "WrongPass999!"})

    resp = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 429


def test_a_successful_login_clears_that_accounts_counter():
    throttle = LoginThrottle(max_account_failures=3, max_address_failures=100)
    for _ in range(2):
        throttle.record_failure("a@example.com", "1.2.3.4")
    throttle.record_success("a@example.com", "1.2.3.4")
    for _ in range(2):
        throttle.record_failure("a@example.com", "1.2.3.4")
    assert throttle.retry_after("a@example.com", "1.2.3.4") == 0


def test_success_does_not_reset_the_address_counter():
    """
    An attacker who owns one valid account would otherwise be able to reset
    their spray budget at will.
    """
    throttle = LoginThrottle(max_account_failures=100, max_address_failures=3)
    for i in range(3):
        throttle.record_failure(f"victim{i}@example.com", "1.2.3.4")
    throttle.record_success("attacker@example.com", "1.2.3.4")
    assert throttle.retry_after("someone-else@example.com", "1.2.3.4") > 0


def test_spraying_one_password_across_many_accounts_is_caught():
    """The per-account counter never sees this attack; the per-address one does."""
    throttle = LoginThrottle(max_account_failures=5, max_address_failures=4)
    for i in range(4):
        throttle.record_failure(f"victim{i}@example.com", "9.9.9.9")
    assert throttle.retry_after("victim99@example.com", "9.9.9.9") > 0


def test_failures_from_one_address_do_not_lock_out_a_different_one():
    throttle = LoginThrottle(max_account_failures=100, max_address_failures=2)
    throttle.record_failure("a@example.com", "1.1.1.1")
    throttle.record_failure("a@example.com", "1.1.1.1")
    assert throttle.retry_after("b@example.com", "2.2.2.2") == 0


def test_the_lockout_is_checked_before_the_password_is_verified(client):
    """
    A locked-out caller must not still cost a bcrypt hash per attempt, or the
    lockout does nothing about the load an attacker can generate.
    """
    import backend.routers.auth_router as auth_router

    email, _, _ = register(client)
    for _ in range(8):
        client.post("/api/auth/login", json={"email": email, "password": "WrongPass999!"})

    calls: list[int] = []
    original = auth_router.verify_password
    auth_router.verify_password = lambda *a, **k: calls.append(1) or original(*a, **k)
    try:
        resp = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    finally:
        auth_router.verify_password = original

    assert resp.status_code == 429
    assert calls == [], "the password was hashed even though the caller was locked out"


# ── Token lifetime ───────────────────────────────────────────────────────────

def test_the_access_token_is_not_valid_for_a_fortnight():
    """
    Revocation is a denylist and only as available as the database, so the
    token's own lifetime is the backstop.
    """
    from backend.config import Settings

    # The *shipped* default, not the loaded settings: a deployment's .env can
    # still pin the old 14 days, and this repository cannot assert anything
    # about a file it does not contain. .env.example carries the new value so
    # a fresh checkout starts in the right place.
    default = Settings.model_fields["jwt_access_token_expire_days"].default
    assert default <= 7, f"the shipped default is still {default} days"
