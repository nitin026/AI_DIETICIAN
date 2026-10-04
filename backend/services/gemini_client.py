"""
services/gemini_client.py

The one place that knows how to address the Gemini REST API.

Two things used to be repeated at every call site and both were wrong:

* The API key travelled as a `?key=` query parameter. httpx puts the full URL
  in `HTTPStatusError` messages, so every 4xx/5xx wrote the key into
  logs/app.log — and job errors echoed it to the client. The key now goes in the
  `x-goog-api-key` header, which never appears in an exception message.
* Each module carried its own default model id, and three of them still named
  `gemini-1.5-flash`, which Google has retired (404). The default now lives here
  and in Settings.gemini_model, and per-task overrides keep their env names.
"""
from __future__ import annotations

import os

DEFAULT_MODEL = "gemini-2.5-flash"
API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


def api_key() -> str:
    return os.environ.get("GEMINI_API_KEY", "").strip()


def model(task_env: str | None = None) -> str:
    """Resolve the model id: task override (e.g. GEMINI_VISION_MODEL), then GEMINI_MODEL."""
    if task_env:
        override = os.environ.get(task_env, "").strip()
        if override:
            return override
    return os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL


def url(model_id: str, method: str = "generateContent") -> str:
    return f"{API_BASE}/{model_id}:{method}"


def headers(key: str) -> dict[str, str]:
    return {"x-goog-api-key": key}
