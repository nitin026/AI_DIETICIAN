"""
tests/test_llm_resilience.py
============================

Regression tests for audit items 4, 5 and 8.

Item 5 — HTTP 429 was not retried. `_retry_decorator` retried only
`TimeoutException` and `NetworkError`; a rate limit arrives as
`HTTPStatusError`, so it counted as permanent and dropped straight to the
caller's fallback. Measured with a working model, 6 of 7 meal-plan days fell
back to the template purely from free-tier 429s.

Item 4 — /health reported "healthy" while every LLM call returned 404 for a
decommissioned model.

Item 8 — `load_dotenv(override=True)` stamped the checked-in .env over the real
process environment, so container configuration was silently ignored.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.services import llm_service


def _status_error(status: int, headers: dict | None = None) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://api.example/v1/chat/completions")
    response = httpx.Response(status, headers=headers or {}, request=request)
    return httpx.HTTPStatusError("boom", request=request, response=response)


# ── Item 5: what counts as retryable ─────────────────────────────────────────

@pytest.mark.parametrize("status,expected", [
    (429, True),    # the one that mattered
    (408, True),
    (500, True),
    (502, True),
    (503, True),
    (504, True),
    (400, False),
    (401, False),
    (403, False),
    (404, False),   # decommissioned model: retrying only delays the error
    (422, False),
])
def test_retryable_statuses(status, expected):
    assert llm_service.is_retryable(_status_error(status)) is expected


def test_network_and_timeout_errors_stay_retryable():
    request = httpx.Request("POST", "https://api.example/x")
    assert llm_service.is_retryable(httpx.ConnectTimeout("t", request=request)) is True
    assert llm_service.is_retryable(httpx.ConnectError("n", request=request)) is True


def test_unrelated_exceptions_are_not_retried():
    assert llm_service.is_retryable(ValueError("bad json")) is False


# ── Item 5: Retry-After is honoured ──────────────────────────────────────────

def test_retry_after_seconds_form():
    assert llm_service.retry_after_seconds(_status_error(429, {"retry-after": "7"})) == 7.0


def test_retry_after_is_capped():
    delay = llm_service.retry_after_seconds(_status_error(429, {"retry-after": "600"}))
    assert delay == llm_service.MAX_RETRY_AFTER_SECONDS


def test_retry_after_http_date_form():
    from email.utils import format_datetime
    from datetime import datetime, timedelta, timezone

    when = datetime.now(timezone.utc) + timedelta(seconds=5)
    delay = llm_service.retry_after_seconds(_status_error(429, {"retry-after": format_datetime(when)}))
    assert delay is not None and 0 <= delay <= 10


def test_missing_or_garbage_retry_after_returns_none():
    assert llm_service.retry_after_seconds(_status_error(429)) is None
    assert llm_service.retry_after_seconds(_status_error(429, {"retry-after": "soon"})) is None


# ── Item 5: a rate-limited call actually recovers ────────────────────────────

def test_a_429_is_retried_and_succeeds(monkeypatch):
    """The end-to-end behaviour the fix exists for."""
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MAX_RETRIES", "3")
    calls = {"n": 0}

    class _FakeResponse:
        def __init__(self, status: int) -> None:
            self.status_code = status
            self.headers = {"retry-after": "0"}

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise httpx.HTTPStatusError(
                    "rate limited",
                    request=httpx.Request("POST", "https://api.groq.com/x"),
                    response=httpx.Response(
                        self.status_code,
                        headers=self.headers,
                        request=httpx.Request("POST", "https://api.groq.com/x"),
                    ),
                )

        def json(self) -> dict:
            return {"choices": [{"message": {"content": "recovered"}}]}

    class _FakeClient:
        def __init__(self, *a, **k) -> None: ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, *a, **k):
            calls["n"] += 1
            return _FakeResponse(429 if calls["n"] < 3 else 200)

    monkeypatch.setattr(llm_service.httpx, "AsyncClient", _FakeClient)

    result = asyncio.run(llm_service.call_groq("hi"))
    assert result == "recovered"
    assert calls["n"] == 3, "expected two retries before success"


def test_a_404_is_not_retried(monkeypatch):
    """A decommissioned model must fail fast, not burn the retry budget."""
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MAX_RETRIES", "3")
    calls = {"n": 0}

    class _FakeResponse:
        status_code = 404
        headers: dict = {}

        def raise_for_status(self) -> None:
            raise httpx.HTTPStatusError(
                "not found",
                request=httpx.Request("POST", "https://api.groq.com/x"),
                response=httpx.Response(404, request=httpx.Request("POST", "https://api.groq.com/x")),
            )

    class _FakeClient:
        def __init__(self, *a, **k) -> None: ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, *a, **k):
            calls["n"] += 1
            return _FakeResponse()

    monkeypatch.setattr(llm_service.httpx, "AsyncClient", _FakeClient)

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(llm_service.call_groq("hi"))
    assert calls["n"] == 1, "a 404 must not be retried"


# ── Item 5: the shared throttle ──────────────────────────────────────────────

def test_throttle_caps_concurrent_provider_calls(monkeypatch):
    monkeypatch.setenv("LLM_MAX_CONCURRENT_REQUESTS", "2")
    monkeypatch.setenv("LLM_MIN_REQUEST_INTERVAL_SECONDS", "0")
    llm_service._throttle = llm_service._ProviderThrottle()

    state = {"in_flight": 0, "peak": 0}

    async def worker():
        async with llm_service._throttle:
            state["in_flight"] += 1
            state["peak"] = max(state["peak"], state["in_flight"])
            await asyncio.sleep(0.02)
            state["in_flight"] -= 1

    asyncio.run(_gather(worker, 10))
    assert state["peak"] <= 2, f"throttle let {state['peak']} calls run at once"


async def _gather(worker, count: int):
    await asyncio.gather(*[worker() for _ in range(count)])


# ── Item 4: /health observes the provider ────────────────────────────────────

def test_health_reports_degraded_when_the_model_is_gone(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.main import app

    async def _dead_model(*args, **kwargs):
        raise _status_error(404)

    monkeypatch.setattr(llm_service, "generate", _dead_model)
    llm_service._probe_cache = None

    body = TestClient(app).get("/health").json()
    assert body["status"] == "degraded"
    assert "llm" in body["degraded_components"]
    assert body["llm"]["status"] == "error"
    assert "decommissioned" in body["llm"]["detail"]


def test_health_is_healthy_when_the_provider_answers(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.main import app

    async def _ok(*args, **kwargs):
        return "pong"

    monkeypatch.setattr(llm_service, "generate", _ok)
    llm_service._probe_cache = None

    body = TestClient(app).get("/health").json()
    assert body["status"] == "healthy"
    assert body["degraded_components"] == []
    assert body["llm"]["status"] == "ok"


def test_health_can_skip_the_probe(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.main import app

    async def _boom(*args, **kwargs):
        raise AssertionError("probe should not have run")

    monkeypatch.setattr(llm_service, "generate", _boom)
    llm_service._probe_cache = None

    body = TestClient(app).get("/health?probe_llm=false").json()
    assert body["llm"]["status"] == "not_checked"


# ── Item 8: real environment variables must win over .env ────────────────────

def test_dotenv_does_not_override_the_process_environment():
    """
    `load_dotenv(override=True)` meant `GROQ_MODEL=x docker run ...` was ignored.
    Re-running the module's loader must not clobber an explicitly set variable.
    """
    import os

    from dotenv import load_dotenv

    sentinel = "sentinel/model-id"
    previous = os.environ.get("GROQ_MODEL")
    os.environ["GROQ_MODEL"] = sentinel
    try:
        load_dotenv()                       # exactly what llm_service now does
        assert os.environ["GROQ_MODEL"] == sentinel
        assert llm_service._get_groq_model() == sentinel
    finally:
        if previous is None:
            os.environ.pop("GROQ_MODEL", None)
        else:
            os.environ["GROQ_MODEL"] = previous


def test_no_default_points_at_the_decommissioned_model():
    """The model id that 404'd must not survive anywhere as a default."""
    import os

    from backend.config import Settings

    dead = "llama-3.3-70b-versatile"
    for key in ("GROQ_MODEL", "GROQ_CLINICAL_MODEL", "CLINICAL_LLM_MODEL"):
        assert os.environ.get(key) != dead, f"{key} still points at {dead}"

    settings = Settings()
    assert settings.groq_model != dead
    assert settings.groq_clinical_model != dead
    assert settings.clinical_llm_model != dead


# ── Item 5: adaptive pacing against the provider's token budget ──────────────

def test_throttle_pauses_when_the_token_budget_is_nearly_spent(monkeypatch):
    """
    Retrying alone cannot beat a token-per-minute limit: Groq's free tier here
    is 8,000 tokens/min while one 7-day plan costs roughly 17,000 before any
    retry. The client has to wait for the window instead of spending attempts on
    calls that are certain to 429.
    """
    monkeypatch.setenv("LLM_MAX_CONCURRENT_REQUESTS", "4")
    monkeypatch.setenv("LLM_ADAPTIVE_THROTTLE", "1")
    throttle = llm_service._ProviderThrottle()

    async def scenario():
        throttle._ensure()
        throttle.observe(httpx.Headers({
            "x-ratelimit-limit-tokens": "8000",
            "x-ratelimit-remaining-tokens": "120",     # 1.5% left
            "x-ratelimit-reset-tokens": "0.4s",
        }))
        loop = asyncio.get_running_loop()
        assert throttle._pause_until > loop.time(), "expected a pause to be scheduled"
        started = loop.time()
        async with throttle:
            pass
        return loop.time() - started

    waited = asyncio.run(scenario())
    assert waited >= 0.3, f"throttle did not wait for the budget window (waited {waited:.2f}s)"


def test_throttle_does_not_pause_while_budget_remains(monkeypatch):
    monkeypatch.setenv("LLM_ADAPTIVE_THROTTLE", "1")
    throttle = llm_service._ProviderThrottle()

    async def scenario():
        throttle._ensure()
        throttle.observe(httpx.Headers({
            "x-ratelimit-limit-tokens": "8000",
            "x-ratelimit-remaining-tokens": "6000",    # plenty left
            "x-ratelimit-reset-tokens": "40s",
        }))
        assert throttle._pause_until == 0.0

    asyncio.run(scenario())


def test_throttle_ignores_missing_or_unparseable_headers():
    throttle = llm_service._ProviderThrottle()

    async def scenario():
        throttle._ensure()
        throttle.observe(httpx.Headers({}))
        throttle.observe(httpx.Headers({
            "x-ratelimit-limit-tokens": "8000",
            "x-ratelimit-remaining-tokens": "10",
            "x-ratelimit-reset-tokens": "whenever",
        }))
        assert throttle._pause_until == 0.0

    asyncio.run(scenario())


@pytest.mark.parametrize("raw,expected", [
    ("41.1s", 41.1),
    ("7", 7.0),
    ("1500ms", 1.5),
    ("0.5s", 0.5),
    ("", None),
    ("bogus", None),
])
def test_reset_header_parsing(raw, expected):
    assert llm_service._parse_reset_seconds(raw) == expected


def test_reset_header_is_capped():
    assert llm_service._parse_reset_seconds("10m") == llm_service.MAX_RETRY_AFTER_SECONDS
