"""
Phase 5.8: bounded, sniffed uploads; limits on paid routes; progressive
login delay with a bounded store; one worker by default.
"""
from __future__ import annotations

import io
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings, get_settings
from backend.main import app
from backend.services import llm_service, rate_limit
from backend.services.login_throttle import LoginThrottle
from backend.services.uploads import sniff


@pytest.fixture
def limits_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limits_enabled", True)
    rate_limit.reset_action_limits()
    yield
    rate_limit.reset_action_limits()


def _signup(client):
    resp = client.post("/api/auth/signup", json={
        "email": f"rl_{uuid.uuid4().hex[:10]}@example.com", "password": "TestPass123!", "name": "RL",
        "consents": {"core_service": True, "ai_processing": True}})
    assert resp.status_code == 201, resp.text
    client.cookies.clear()
    data = resp.json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


# ── Uploads ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("head, expected", [
    (b"%PDF-1.4\n", "application/pdf"),
    (bytes([0xFF, 0xD8, 0xFF, 0xE0]), "image/jpeg"),
    (bytes([0x89]) + b"PNG\r\n" + bytes([0x1A]) + b"\n", "image/png"),
    (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
    (b"RIFF\x00\x00\x00\x00WAVEfmt ", "audio/wav"),
    (b"RIFF\x00\x00\x00\x00AVI LIST", None),     # RIFF alone used to pass as an image
    (b"MZ\x90\x00", None),                       # a Windows executable
    (b"<html><script>", None),
])
def test_sniff_reads_the_signature(head, expected):
    assert sniff(head + b"\x00" * 16) == expected


def test_report_upload_trusts_bytes_not_the_filename():
    client = TestClient(app)
    _, headers = _signup(client)
    fake = ("report.pdf", io.BytesIO(b"MZ\x90\x00 not a pdf"), "application/pdf")
    assert client.post("/api/upload-report", headers=headers, files={"file": fake}).status_code == 415


def test_report_upload_is_capped(monkeypatch):
    import backend.routers.report_router as report_router

    monkeypatch.setitem(report_router.LIMITS, "report", 1000)
    client = TestClient(app)
    _, headers = _signup(client)
    big = ("r.pdf", io.BytesIO(b"%PDF-1.4\n" + b"0" * 5000), "application/pdf")
    assert client.post("/api/upload-report", headers=headers, files={"file": big}).status_code == 413


# ── Action limits ────────────────────────────────────────────────────────────

def test_chat_is_limited_per_account(monkeypatch, limits_on):
    async def model(*args, **kwargs):
        return "ok"

    monkeypatch.setattr(llm_service, "generate", model)
    monkeypatch.setitem(rate_limit._action_limiters, "chat", rate_limit.SlidingWindowLimiter(3, 600))
    client = TestClient(app)
    uid, headers = _signup(client)
    other_uid, other = _signup(client)
    codes = [client.post("/chat", headers=headers, json={"user_id": uid, "message": "is ragi good"}).status_code
             for _ in range(4)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429
    # Another account has its own budget.
    assert client.post("/chat", headers=other, json={"user_id": other_uid, "message": "hi"}).status_code == 200


def test_signup_is_limited_per_address(monkeypatch, limits_on):
    monkeypatch.setitem(rate_limit._action_limiters, "signup", rate_limit.SlidingWindowLimiter(2, 3600))
    client = TestClient(app)
    codes = [client.post("/api/auth/signup", json={
        "email": f"bulk_{uuid.uuid4().hex[:10]}@example.com", "password": "TestPass123!", "name": "Bulk"}).status_code
        for _ in range(3)]
    assert codes == [201, 201, 429]


def test_a_refusal_says_when_to_retry(monkeypatch, limits_on):
    from fastapi import HTTPException

    monkeypatch.setitem(rate_limit._action_limiters, "voice", rate_limit.SlidingWindowLimiter(1, 120))
    rate_limit.enforce("voice", "user:x")
    with pytest.raises(HTTPException) as refused:
        rate_limit.enforce("voice", "user:x")
    assert refused.value.status_code == 429 and 0 < int(refused.value.headers["Retry-After"]) <= 121


# ── Login: progressive delay, bounded store ─────────────────────────────────

def test_login_delay_grows_then_caps():
    throttle = LoginThrottle(max_account_failures=3, base_delay_seconds=30, lockout_seconds=900)
    assert [throttle.delay_for(n, 3) for n in (1, 2, 3, 4, 5, 6, 10)] == [0, 0, 30, 60, 120, 240, 900]


def test_first_delay_is_short_not_a_fifteen_minute_lockout():
    throttle = LoginThrottle(max_account_failures=3, max_address_failures=100)
    for _ in range(3):
        throttle.record_failure("victim@example.com", "5.5.5.5")
    assert 0 < throttle.retry_after("victim@example.com", None) <= 31


def test_throttle_store_is_bounded():
    throttle = LoginThrottle(max_keys=100)
    for i in range(1000):
        throttle.record_failure(f"user{i}@example.com", f"10.0.{i // 256}.{i % 256}")
    assert len(throttle._buckets) <= 100


def test_one_worker_by_default():
    assert Settings.model_fields["api_workers"].default == 1
