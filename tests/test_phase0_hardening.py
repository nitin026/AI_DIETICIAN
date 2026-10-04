"""
Phase 0 of the October 2026 audit: the holes that were exploitable as shipped.

* the JWT secret defaulted to a committed string, so anyone could mint tokens;
* the Gemini key travelled in the URL and reached logs and job errors;
* every demo activation shared one account and appended to it.
"""
from __future__ import annotations

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import app
from backend.routers.demo_router import demo_limiter
from backend.services import gemini_client, job_service
from backend.services.auth_service import decode_access_token
from backend.utils.logger import redact

STRONG = "9f2c" * 16
PG = "postgresql+psycopg://u:p@db:5432/dietitian"


# ── JWT secret ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("secret", [
    "",
    "short",
    "ai-dietitian-production-secret-key-change-me",           # the old committed default
    "ai-dietitian-production-secret-key-change-me-for-production",  # the .env.example value
])
def test_insecure_jwt_secrets_refuse_to_start(secret):
    settings = Settings(_env_file=None, jwt_secret_key=secret, app_env="staging")
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        settings.require_secure_settings()


def test_strong_secret_is_accepted():
    Settings(
        _env_file=None, jwt_secret_key=STRONG, app_env="prod", enable_demo_personas=False,
        database_url=PG,
    ).require_secure_settings()


def test_dev_override_only_works_in_dev():
    Settings(
        _env_file=None, jwt_secret_key="", app_env="dev", allow_insecure_dev_secret=True
    ).require_secure_settings()
    with pytest.raises(RuntimeError):
        Settings(
            _env_file=None, jwt_secret_key="", app_env="prod", allow_insecure_dev_secret=True
        ).require_secure_settings()


def test_production_refuses_demo_personas():
    settings = Settings(
        _env_file=None, jwt_secret_key=STRONG, app_env="prod", enable_demo_personas=True,
        database_url=PG,
    )
    with pytest.raises(RuntimeError, match="DEMO"):
        settings.require_secure_settings()


def test_demo_personas_are_off_by_default(monkeypatch):
    monkeypatch.delenv("ENABLE_DEMO_PERSONAS", raising=False)
    enabled = Settings(_env_file=None).enable_demo_personas
    assert enabled is False


def test_settings_repr_hides_credentials():
    settings = Settings(_env_file=None, gemini_api_key="AIzaVISIBLE", jwt_secret_key=STRONG)
    assert "AIzaVISIBLE" not in repr(settings)
    assert STRONG not in repr(settings)


# ── Gemini key handling ─────────────────────────────────────────────────────

def test_gemini_key_goes_in_a_header_not_the_url():
    url = gemini_client.url("some-model")
    assert "key=" not in url
    assert gemini_client.headers("AIzaSECRET") == {"x-goog-api-key": "AIzaSECRET"}


def test_default_gemini_model_is_not_the_retired_one(monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_VISION_MODEL", raising=False)
    assert not gemini_client.model("GEMINI_VISION_MODEL").startswith("gemini-1.5")


def test_log_redaction_covers_the_leak_seen_in_app_log():
    line = (
        "Client error '404 Not Found' for url 'https://generativelanguage.googleapis.com"
        "/v1beta/models/gemini-1.5-flash:generateContent?key=AIzaSyA1b2C3d4E5f6G7h8I9j0KLmnop'"
    )
    cleaned = redact(line)
    assert "AIzaSy" not in cleaned
    assert "key=<redacted>" in cleaned


def test_failed_job_does_not_echo_exception_text():
    async def scenario():
        async def boom(job):
            raise httpx.HTTPError("GET https://x/?key=AIzaSyLEAKED000000000000000000 failed")

        job = job_service.submit("meal_plan", "user-1", boom)
        await job.task
        return job

    job = asyncio.run(scenario())
    assert job.status == "failed"
    assert "AIza" not in job.error
    assert "HTTPError" not in job.error
    assert job.id[:8] in job.error


# ── Demo personas ───────────────────────────────────────────────────────────

@pytest.fixture
def demo_client():
    demo_limiter.reset()
    yield TestClient(app)
    demo_limiter.reset()


def test_each_demo_activation_gets_its_own_account(demo_client):
    first = demo_client.post("/api/demo/activate", json={"persona_key": "rahul"})
    second = demo_client.post("/api/demo/activate", json={"persona_key": "rahul"})
    assert first.status_code == second.status_code == 200
    sub_1 = decode_access_token(first.json()["access_token"])["sub"]
    sub_2 = decode_access_token(second.json()["access_token"])["sub"]
    assert sub_1 != sub_2
    assert sub_1.startswith("demo-")


def test_demo_activation_is_rate_limited(demo_client):
    codes = [
        demo_client.post("/api/demo/activate", json={"persona_key": "rahul"}).status_code
        for _ in range(6)
    ]
    assert codes[:5] == [200] * 5
    assert codes[5] == 429


def test_demo_status_reports_the_flag(demo_client):
    assert demo_client.get("/api/demo/status").json() == {"enabled": True}
