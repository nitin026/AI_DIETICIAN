"""
services/llm_service.py
Unified LLM interface supporting Gemini, Groq, HuggingFace, and Ollama.
Reads API keys directly from environment to bypass any caching issues.
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import re
from typing import Any, AsyncIterator

import httpx
from dotenv import load_dotenv
from loguru import logger
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from backend.services.langsmith_service import text_payload, trace_full_payloads, trace_run
from backend.utils.validators import extract_json

# Load .env without override: a real environment variable must win.
#
# This was `load_dotenv(override=True)`, which stamped the checked-in .env over
# the process environment on every import. In Docker, Kubernetes, Heroku or CI —
# anywhere configuration arrives as environment variables — the file silently
# won, so `GROQ_MODEL=... docker run` had no effect.
load_dotenv()

#: HTTP statuses worth retrying. 429 is the important one: the meal planner fans
#: out 3 days at a time and each day can issue up to 3 generate + 3 critique
#: calls, so a free-tier key rate-limits routinely. Treating that as permanent
#: is what silently dropped 6 of 7 days onto the template fallback.
RETRYABLE_STATUS = frozenset({408, 409, 425, 429, 500, 502, 503, 504})

#: Ceiling on a server-supplied Retry-After or budget-reset hint. Sized to cover
#: one full token-per-minute window — a shorter cap would give up while the
#: budget was still refilling — but not so long that a request appears to hang.
MAX_RETRY_AFTER_SECONDS = 65.0


def _get_groq_key() -> str:
    """Read Groq key fresh from environment each call — bypasses lru_cache issues."""
    key = os.environ.get("GROQ_API_KEY", "").strip()
    return key


def _get_provider() -> str:
    return os.environ.get("LLM_PROVIDER", "groq").strip().lower()


def _get_task_provider(task: str | None = None, provider: str | None = None) -> str:
    """Resolve the best provider for a specific task, falling back to LLM_PROVIDER."""
    if provider:
        return provider.strip().lower()
    if task:
        env_key = f"{task.upper()}_LLM_PROVIDER"
        configured = os.environ.get(env_key, "").strip().lower()
        if configured:
            return configured
    return _get_provider()


def get_task_model(task: str) -> tuple[str, str]:
    """Return the configured provider and model name for status reporting."""
    provider = _get_task_provider(task=task)
    return provider, _get_model_for_provider(provider, task=task)


def _get_model_for_provider(provider: str, task: str | None = None) -> str:
    if task == "clinical":
        return _get_clinical_model(provider)
    models = {
        "gemini": _get_gemini_model,
        "groq": _get_groq_model,
        "huggingface": _get_hf_model,
        "biomistral": _get_biomistral_model,
        "ollama": _get_ollama_model,
    }
    getter = models.get(provider)
    return getter() if getter else "unknown"


def _get_clinical_model(provider: str) -> str:
    specific = os.environ.get("CLINICAL_LLM_MODEL", "").strip()
    if specific:
        return specific
    if provider == "groq":
        return os.environ.get("GROQ_CLINICAL_MODEL", "openai/gpt-oss-120b").strip()
    if provider == "huggingface":
        return os.environ.get("HF_CLINICAL_MODEL_ID", "aaditya/Llama3-OpenBioLLM-70B").strip()
    return _get_model_for_provider(provider)


def _get_task_fallback_provider(task: str | None = None, provider: str | None = None) -> str:
    if provider:
        return provider.strip().lower()
    if task:
        env_key = f"{task.upper()}_FALLBACK_LLM_PROVIDER"
        configured = os.environ.get(env_key, "").strip().lower()
        if configured:
            return configured
    return ""


def _get_gemini_key() -> str:
    return os.environ.get("GEMINI_API_KEY", "").strip()


def _get_gemini_model() -> str:
    return os.environ.get("GEMINI_MODEL", "gemini-1.5-flash").strip()


def _get_groq_model() -> str:
    return os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b").strip()


def _get_ollama_url() -> str:
    return os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434").strip()


def _get_ollama_model() -> str:
    return os.environ.get("OLLAMA_MODEL", "llama3.1").strip()


def _get_hf_token() -> str:
    return os.environ.get("HF_API_TOKEN", "").strip()


def _get_hf_model() -> str:
    return os.environ.get("HF_MODEL_ID", "mistralai/Mistral-7B-Instruct-v0.3").strip()


def _get_biomistral_model() -> str:
    return os.environ.get("BIOMISTRAL_MODEL_ID", "m/biomistral").strip()


def _get_biomistral_url() -> str:
    return os.environ.get("BIOMISTRAL_BASE_URL", _get_ollama_url()).strip()


def _get_biomistral_meal_schema() -> dict[str, Any]:
    meal = {
        "type": "object",
        "properties": {
            "n": {
                "type": "string",
                "description": "Specific authentic Indian dish name, never a generic meal label",
            },
            "i": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Three to five ingredients used by the named dish",
            },
        },
        "required": ["n", "i"],
    }
    return {
        "type": "object",
        "properties": {
            key: meal for key in ("b", "m", "l", "e", "d")
        },
        "required": ["b", "m", "l", "e", "d"],
    }


def _get_timeout() -> int:
    return int(os.environ.get("LLM_TIMEOUT_SECONDS", "120"))


def _get_max_retries() -> int:
    return int(os.environ.get("LLM_MAX_RETRIES", "3"))


def is_retryable(exc: BaseException) -> bool:
    """
    Whether a failed provider call is worth repeating.

    Previously only `TimeoutException` and `NetworkError` were retried, so an
    HTTP 429 — which arrives as `HTTPStatusError` — counted as a permanent
    failure and dropped straight to the caller's fallback. A rate limit is the
    single most retryable condition there is.

    A 4xx that is not in RETRYABLE_STATUS stays permanent: retrying a 401 or a
    404 for a decommissioned model just delays the error by ten seconds.
    """
    if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in RETRYABLE_STATUS
    return False


def retry_after_seconds(exc: BaseException) -> float | None:
    """Honour a provider's `Retry-After`, in either the seconds or HTTP-date form."""
    if not isinstance(exc, httpx.HTTPStatusError):
        return None
    raw = exc.response.headers.get("retry-after")
    if not raw:
        return None
    try:
        return max(0.0, min(float(raw), MAX_RETRY_AFTER_SECONDS))
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime
        from datetime import datetime, timezone

        target = parsedate_to_datetime(raw)
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        delay = (target - datetime.now(timezone.utc)).total_seconds()
        return max(0.0, min(delay, MAX_RETRY_AFTER_SECONDS))
    except Exception:
        return None


def _wait_with_retry_after(retry_state) -> float:  # noqa: ANN001  (tenacity callback)
    """
    Exponential backoff, overridden by the server's own Retry-After when present.

    Jitter matters here: the meal planner fires several days concurrently, and
    without it every one of them would wake at the same instant and rate-limit
    each other again.
    """
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    server_delay = retry_after_seconds(exc) if exc else None
    if server_delay is not None:
        return server_delay + random.uniform(0, 0.5)
    backoff = wait_exponential(multiplier=1, min=2, max=10)(retry_state)
    return backoff + random.uniform(0, 0.75)


def _log_retry(retry_state) -> None:  # noqa: ANN001  (tenacity callback)
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else "-"
    logger.warning(
        "LLM call failed (attempt {}/{}, status {}): {}. Retrying.",
        retry_state.attempt_number, _get_max_retries(), status, exc,
    )


def _retry_decorator():
    return retry(
        retry=retry_if_exception(is_retryable),
        stop=stop_after_attempt(_get_max_retries()),
        wait=_wait_with_retry_after,
        before_sleep=_log_retry,
        reraise=True,
    )


#: Pause once the remaining token budget drops below this fraction of the limit.
_BUDGET_PAUSE_FRACTION = 0.15


class _ProviderThrottle:
    """
    Process-wide pacing for provider calls: a concurrency cap, an optional
    minimum gap, and a pause driven by the provider's own rate-limit headers.

    `MEAL_PLAN_CONCURRENCY` only limits how many *days* are generated at once.
    Each day issues up to 3 generate plus 3 critique calls, so one meal-plan
    request can put well over a dozen calls in flight and rate-limit itself.

    The adaptive part matters more than the cap. Groq's free tier here is
    8,000 tokens per minute, while one 7-day plan costs roughly 17,000 tokens
    before any retry — so blind retrying cannot win: the budget is consumed
    faster than it refills. Reading `x-ratelimit-remaining-tokens` and
    `x-ratelimit-reset-tokens` off every response lets the client wait for the
    window to roll over instead of spending its attempts on calls that are
    certain to 429.
    """

    def __init__(self) -> None:
        self._semaphore: asyncio.Semaphore | None = None
        self._lock: asyncio.Lock | None = None
        self._next_allowed = 0.0
        self._pause_until = 0.0
        self._configured_limit = 0

    def _ensure(self) -> tuple[asyncio.Semaphore, asyncio.Lock]:
        limit = max(1, int(os.environ.get("LLM_MAX_CONCURRENT_REQUESTS", "4")))
        if self._semaphore is None or limit != self._configured_limit:
            self._semaphore = asyncio.Semaphore(limit)
            self._configured_limit = limit
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._semaphore, self._lock

    def observe(self, headers) -> None:  # noqa: ANN001  (httpx.Headers)
        """
        Learn the remaining budget from a response.

        Called for successes and rate-limit rejections alike — the headers are
        present on both, and reacting before the budget is gone is the point.
        """
        if os.environ.get("LLM_ADAPTIVE_THROTTLE", "1").strip().lower() not in {"1", "true", "yes"}:
            return
        try:
            remaining = headers.get("x-ratelimit-remaining-tokens")
            limit = headers.get("x-ratelimit-limit-tokens")
            reset = headers.get("x-ratelimit-reset-tokens")
            if remaining is None or limit is None or reset is None:
                return
            remaining_f, limit_f = float(remaining), float(limit)
            if limit_f <= 0 or remaining_f > limit_f * _BUDGET_PAUSE_FRACTION:
                return
            seconds = _parse_reset_seconds(reset)
            if seconds is None:
                return
        except (TypeError, ValueError):
            return

        try:
            now = asyncio.get_running_loop().time()
        except RuntimeError:
            return
        self._pause_until = max(self._pause_until, now + seconds)
        logger.info(
            "Token budget nearly spent ({}/{} left); pausing provider calls for {:.1f}s.",
            remaining, limit, seconds,
        )

    async def __aenter__(self) -> "_ProviderThrottle":
        semaphore, lock = self._ensure()
        await semaphore.acquire()
        min_interval = float(os.environ.get("LLM_MIN_REQUEST_INTERVAL_SECONDS", "0") or 0)
        async with lock:
            now = asyncio.get_running_loop().time()
            wait_for = max(0.0, self._pause_until - now)
            if min_interval > 0:
                wait_for = max(wait_for, self._next_allowed - now)
                self._next_allowed = max(now, self._next_allowed, self._pause_until) + min_interval
        if wait_for > 0:
            await asyncio.sleep(wait_for)
        return self

    async def __aexit__(self, *_exc: object) -> None:
        if self._semaphore is not None:
            self._semaphore.release()


def _parse_reset_seconds(raw: str) -> float | None:
    """
    Parse a rate-limit reset value such as "41.1s", "2m59.56s" or "1500ms".

    Providers are not consistent here and an unparsed value must not become a
    zero-second wait, which would defeat the pause entirely.
    """
    text = str(raw).strip().lower()
    if not text:
        return None
    match = re.fullmatch(
        r"(?:(\d+(?:\.\d+)?)m(?!s))?(?:(\d+(?:\.\d+)?)m?s)?", text
    )
    if match and any(match.groups()):
        minutes = float(match.group(1) or 0)
        tail = float(match.group(2) or 0)
        seconds = minutes * 60 + (tail / 1000 if text.endswith("ms") else tail)
    else:
        try:
            seconds = float(text)
        except ValueError:
            return None
    return max(0.0, min(seconds, MAX_RETRY_AFTER_SECONDS))


_throttle = _ProviderThrottle()


def _rate_limited(func):
    """Apply the shared throttle to one provider call. Sits inside the retry."""

    async def wrapper(*args, **kwargs):
        async with _throttle:
            return await func(*args, **kwargs)

    wrapper.__name__ = getattr(func, "__name__", "provider_call")
    wrapper.__doc__ = func.__doc__
    return wrapper


@_retry_decorator()
@_rate_limited
async def call_gemini(prompt: str, system: str = "", *, json_mode: bool = False) -> str:
    """Call Google Gemini via the Generative Language REST API."""
    key = _get_gemini_key()

    if not key:
        raise ValueError(
            "\n\nGEMINI_API_KEY is empty.\n"
            "Add this to your .env file:\n"
            "GEMINI_API_KEY=your_google_ai_studio_key_here\n"
            "LLM_PROVIDER=gemini\n"
            "GEMINI_MODEL=gemini-2.5-flash\n"
        )

    model = _get_gemini_model()
    logger.debug("Calling Gemini | model={} | prompt_len={}", model, len(prompt))

    payload: dict[str, Any] = {
        "contents": [
            {
                "role": "user",
                "parts": [{"text": prompt}],
            }
        ],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": int(os.environ.get("GEMINI_MAX_OUTPUT_TOKENS", "8192")),
        },
    }
    if json_mode:
        payload["generationConfig"]["responseMimeType"] = "application/json"
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}

    async with httpx.AsyncClient(timeout=_get_timeout()) as client:
        response = await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            params={"key": key},
            json=payload,
        )
        response.raise_for_status()
        data = response.json()

    parts = data["candidates"][0]["content"].get("parts", [])
    result = "".join(part.get("text", "") for part in parts).strip()
    logger.debug("Gemini response received | len={}", len(result))
    return result


@_retry_decorator()
@_rate_limited
async def call_groq(prompt: str, system: str = "", *, json_mode: bool = False, model: str | None = None) -> str:
    """Call Groq API (free, fast — recommended)."""
    key = _get_groq_key()

    if not key:
        raise ValueError(
            "\n\n❌ GROQ_API_KEY is empty!\n"
            "Make sure your .env file contains:\n"
            "GROQ_API_KEY=gsk_your_actual_key_here\n"
            "Get a free key at: https://console.groq.com\n"
        )

    model = model or _get_groq_model()
    logger.debug("Calling Groq | model={} | prompt_len={}", model, len(prompt))

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": int(os.environ.get("GROQ_MAX_TOKENS", "8000")),
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    async with httpx.AsyncClient(timeout=_get_timeout()) as client:
        response = await client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        # Observed before raise_for_status so a 429's own headers still teach the
        # throttle how long the budget needs to refill.
        _throttle.observe(response.headers)
        response.raise_for_status()
        result = response.json()["choices"][0]["message"]["content"]
        logger.debug("Groq response received | len={}", len(result))
        return result


@_retry_decorator()
@_rate_limited
async def call_huggingface(prompt: str, system: str = "", *, model: str | None = None) -> str:
    """Call HuggingFace Router API (new 2025 format)."""
    token = _get_hf_token()
    model = model or _get_hf_model()

    if not token:
        raise ValueError("HF_API_TOKEN is empty in .env")

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    async with httpx.AsyncClient(timeout=_get_timeout()) as client:
        response = await client.post(
            "https://router.huggingface.co/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": messages,
                "temperature": 0.2,
                "max_tokens": 2048,
            },
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]


@_rate_limited
async def call_biomistral(prompt: str, system: str = "") -> str:
    """Call the completion-only local BioMistral model through Ollama."""
    timeout = int(os.environ.get("BIOMISTRAL_TIMEOUT_SECONDS", "300"))
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            f"{_get_biomistral_url()}/api/generate",
            json={
                "model": _get_biomistral_model(),
                "system": system,
                "prompt": prompt,
                "stream": False,
                "format": _get_biomistral_meal_schema(),
                "options": {
                    "temperature": 0,
                    "num_predict": int(os.environ.get("BIOMISTRAL_MAX_TOKENS", "500")),
                },
            },
        )
        if response.status_code == 404:
            raise ValueError(
                f"BioMistral model '{_get_biomistral_model()}' is not installed. "
                f"Run: ollama pull {_get_biomistral_model()}"
            )
        response.raise_for_status()
        return response.json()["response"]


@_retry_decorator()
@_rate_limited
async def call_ollama(prompt: str, system: str = "") -> str:
    """Call local Ollama server."""
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    async with httpx.AsyncClient(timeout=_get_timeout()) as client:
        response = await client.post(
            f"{_get_ollama_url()}/api/chat",
            json={
                "model": _get_ollama_model(),
                "messages": messages,
                "stream": False,
                "options": {"temperature": 0.2},
            },
        )
        response.raise_for_status()
        return response.json()["message"]["content"]


#: Cached provider reachability, as (checked_at_monotonic, result).
_probe_cache: tuple[float, dict[str, Any]] | None = None
_PROBE_TTL_SECONDS = 60.0


async def probe_provider(task: str = "chat", *, force: bool = False) -> dict[str, Any]:
    """
    Cheap liveness check for the configured LLM, for /health.

    The audit found `GROQ_MODEL` pointing at a decommissioned model. Every call
    returned 404, every caller caught it and logged a warning, and /health went
    on reporting "healthy" while no AI feature in the product worked. A health
    check that cannot observe its most important dependency is decorative.

    Cached for a minute and hard-bounded at 10s so /health stays cheap enough to
    poll and cannot itself hang.
    """
    global _probe_cache

    loop_time = asyncio.get_running_loop().time()
    if not force and _probe_cache is not None:
        checked_at, cached = _probe_cache
        if loop_time - checked_at < _PROBE_TTL_SECONDS:
            return cached

    provider = _get_task_provider(task=task)
    model = _get_model_for_provider(provider, task=task)
    result: dict[str, Any] = {"provider": provider, "model": model}

    try:
        async with asyncio.timeout(10):
            await generate("ping", task=task)
        result["status"] = "ok"
    except Exception as exc:
        result["status"] = "error"
        result["detail"] = _describe_provider_error(exc)
        logger.error("LLM provider probe failed ({} {}): {}", provider, model, result["detail"])

    _probe_cache = (loop_time, result)
    return result


def _describe_provider_error(exc: BaseException) -> str:
    """A short, actionable reason — not a stack trace — for the health payload."""
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status == 404:
            return (
                "Model not found. It has probably been decommissioned by the provider; "
                "check the configured model id against the provider's model list."
            )
        if status in (401, 403):
            return "Provider rejected the API key."
        if status == 429:
            return "Provider rate limit reached."
        return f"Provider returned HTTP {status}."
    if isinstance(exc, httpx.TimeoutException):
        return "Provider timed out."
    if isinstance(exc, (httpx.NetworkError, asyncio.TimeoutError)):
        return "Could not reach the provider."
    return f"{type(exc).__name__}: {exc}"


async def generate(
    prompt: str,
    system: str = "",
    *,
    task: str | None = None,
    provider: str | None = None,
) -> str:
    """Route to the configured LLM provider."""
    provider = _get_task_provider(task=task, provider=provider)
    task_label = task or "default"
    logger.info("LLM task: {} | provider: {} | prompt_len: {}", task_label, provider, len(prompt))

    async def call_text_provider(provider_name: str) -> str:
        inputs = {
            "task": task_label,
            "provider": provider_name,
            "model": _get_model_for_provider(provider_name, task=task_label),
            "json_mode": False,
            **text_payload("prompt", prompt),
            **text_payload("system", system),
        }
        with trace_run("LLM Provider Call", "llm", inputs=inputs) as run:
            if provider_name == "groq":
                result = await call_groq(prompt, system, model=inputs["model"])
            elif provider_name == "gemini":
                result = await call_gemini(prompt, system)
            elif provider_name == "huggingface":
                result = await call_huggingface(prompt, system, model=inputs["model"])
            elif provider_name == "biomistral":
                result = await call_biomistral(prompt, system)
            elif provider_name == "ollama":
                result = await call_ollama(prompt, system)
            else:
                raise ValueError(f"Unknown LLM_PROVIDER '{provider_name}'. Use: gemini | groq | huggingface | biomistral | ollama")
            outputs: dict[str, Any] = {"response_chars": len(result)}
            if trace_full_payloads():
                outputs["response"] = result
            run.end(outputs=outputs)
            return result

    try:
        return await call_text_provider(provider)
    except Exception as exc:
        fallback_provider = _get_task_fallback_provider(task)
        if not fallback_provider or fallback_provider == provider:
            raise
        logger.warning(
            "LLM task '{}' failed on provider '{}' ({}); trying fallback provider '{}'.",
            task_label,
            provider,
            exc,
            fallback_provider,
        )
        return await call_text_provider(fallback_provider)


#: Providers whose APIs we can consume incrementally. Anything else produces
#: its answer in one piece, and this module says so rather than pretending.
STREAMING_PROVIDERS = frozenset({"groq", "huggingface", "gemini", "ollama"})


def supports_streaming(task: str | None = None, provider: str | None = None) -> bool:
    return _get_task_provider(task=task, provider=provider) in STREAMING_PROVIDERS


async def stream(
    prompt: str,
    system: str = "",
    *,
    task: str | None = None,
    provider: str | None = None,
) -> AsyncIterator[str]:
    """
    Yield the model's answer in pieces, as the model produces them.

    Deliberately *not* wrapped in the retry decorator. Retrying a stream that
    has already yielded text would replay part of the answer to the caller,
    and there is no way to un-send it. If the request fails before the first
    piece arrives the caller can fall back to `generate()`; once text is
    flowing, a failure is a failure.

    Providers outside STREAMING_PROVIDERS yield their whole answer as a single
    piece. That is honest: the answer really did arrive all at once.
    """
    provider = _get_task_provider(task=task, provider=provider)
    task_label = task or "default"
    logger.info(
        "LLM stream: {} | provider: {} | prompt_len: {}", task_label, provider, len(prompt)
    )

    if provider not in STREAMING_PROVIDERS:
        yield await generate(prompt, system, task=task, provider=provider)
        return

    model = _get_model_for_provider(provider, task=task_label)
    async with _throttle:
        if provider == "gemini":
            iterator = _stream_gemini(prompt, system, model)
        elif provider == "ollama":
            iterator = _stream_ollama(prompt, system, model)
        else:
            iterator = _stream_openai_compatible(prompt, system, model, provider)
        async for piece in iterator:
            if piece:
                yield piece


def _chat_messages(prompt: str, system: str) -> list[dict[str, str]]:
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    return messages


async def _stream_openai_compatible(
    prompt: str, system: str, model: str, provider: str
) -> AsyncIterator[str]:
    """Groq and the HuggingFace router both speak the OpenAI streaming format."""
    if provider == "groq":
        url = "https://api.groq.com/openai/v1/chat/completions"
        key = _get_groq_key()
    else:
        url = "https://router.huggingface.co/v1/chat/completions"
        key = _get_hf_token()
    if not key:
        raise ValueError(f"No API key configured for provider '{provider}'")

    payload = {
        "model": model,
        "messages": _chat_messages(prompt, system),
        "temperature": 0.2,
        "max_tokens": int(os.environ.get("GROQ_MAX_TOKENS", "8000")),
        "stream": True,
    }
    async with httpx.AsyncClient(timeout=_get_timeout()) as client:
        async with client.stream(
            "POST", url,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=payload,
        ) as response:
            _throttle.observe(response.headers)
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choices = chunk.get("choices") or []
                if choices:
                    yield choices[0].get("delta", {}).get("content") or ""


async def _stream_gemini(prompt: str, system: str, model: str) -> AsyncIterator[str]:
    key = _get_gemini_key()
    if not key:
        raise ValueError("GEMINI_API_KEY is empty")

    payload: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": int(os.environ.get("GEMINI_MAX_OUTPUT_TOKENS", "8192")),
        },
    }
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:streamGenerateContent"
    )
    async with httpx.AsyncClient(timeout=_get_timeout()) as client:
        async with client.stream(
            "POST", url, params={"key": key, "alt": "sse"}, json=payload
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                try:
                    chunk = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
                for candidate in chunk.get("candidates", []):
                    for part in candidate.get("content", {}).get("parts", []):
                        yield part.get("text") or ""


async def _stream_ollama(prompt: str, system: str, model: str) -> AsyncIterator[str]:
    """Ollama streams newline-delimited JSON rather than SSE."""
    async with httpx.AsyncClient(timeout=_get_timeout()) as client:
        async with client.stream(
            "POST",
            f"{_get_ollama_url()}/api/chat",
            json={
                "model": model or _get_ollama_model(),
                "messages": _chat_messages(prompt, system),
                "stream": True,
                "options": {"temperature": 0.2},
            },
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.strip():
                    continue
                try:
                    chunk = json.loads(line)
                except json.JSONDecodeError:
                    continue
                yield chunk.get("message", {}).get("content") or ""
                if chunk.get("done"):
                    return


async def generate_json(
    prompt: str,
    system: str = "",
    *,
    task: str | None = None,
    provider: str | None = None,
) -> Any:
    """Generate and parse a JSON response from the LLM."""
    provider = _get_task_provider(task=task, provider=provider)
    task_label = task or "default_json"
    logger.info("LLM JSON task: {} | provider: {} | prompt_len: {}", task_label, provider, len(prompt))

    async def call_json_provider(provider_name: str) -> str:
        inputs = {
            "task": task_label,
            "provider": provider_name,
            "model": _get_model_for_provider(provider_name, task=task_label),
            "json_mode": True,
            **text_payload("prompt", prompt),
            **text_payload("system", system),
        }
        with trace_run("LLM Provider Call", "llm", inputs=inputs) as run:
            if provider_name == "gemini":
                result = await call_gemini(prompt, system, json_mode=True)
            elif provider_name == "groq":
                result = await call_groq(prompt, system, json_mode=True, model=inputs["model"])
            elif provider_name == "huggingface":
                result = await call_huggingface(prompt, system, model=inputs["model"])
            elif provider_name == "biomistral":
                result = await call_biomistral(prompt, system)
            elif provider_name == "ollama":
                result = await call_ollama(prompt, system)
            else:
                raise ValueError(f"Unknown LLM_PROVIDER '{provider_name}'. Use: gemini | groq | huggingface | biomistral | ollama")
            outputs: dict[str, Any] = {"response_chars": len(result)}
            if trace_full_payloads():
                outputs["response"] = result
            run.end(outputs=outputs)
            return result

    try:
        raw = await call_json_provider(provider)
    except Exception as exc:
        fallback_provider = _get_task_fallback_provider(task)
        if not fallback_provider or fallback_provider == provider:
            raise
        logger.warning(
            "LLM JSON task '{}' failed on provider '{}' ({}); trying fallback provider '{}'.",
            task_label,
            provider,
            exc,
            fallback_provider,
        )
        raw = await call_json_provider(fallback_provider)
    with trace_run(
        "Parse LLM JSON",
        "parser",
        inputs={"task": task_label, "raw_chars": len(raw)},
    ) as run:
        parsed = extract_json(raw)
        run.end(outputs={"parsed_type": type(parsed).__name__})
        return parsed
