"""
tests/test_bounded_queries.py
=============================

Regression tests for audit item 19.

`storage.list_records()` had no limit. Every one of its twenty-odd callers
loaded a user's entire history into memory and serialised it: `GET
/chat/history/{id}` returned every message the account had ever sent, and the
clinic dashboard did the same for every patient on the roster on every page
load. Nothing breaks at a hundred rows. It degrades quietly, and the failure
arrives long after the code that caused it.

Also covered: `max_chat_history_messages` was a declared setting that nothing
read, so changing it did nothing.
"""
from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.main import app
from backend.services.storage_service import DEFAULT_RECORD_LIMIT, storage


@pytest.fixture
def user_with_history():
    """A user with more chat messages than anyone wants to read at once."""
    user_id = f"bounded-{uuid.uuid4().hex[:10]}"
    for index in range(40):
        storage.append(
            "chat_messages",
            {"user_id": user_id, "role": "user", "content": f"message {index:03d}"},
        )
    return user_id


# ── The limit exists and is applied ──────────────────────────────────────────

def test_list_records_is_bounded_by_default(user_with_history):
    assert DEFAULT_RECORD_LIMIT > 0
    records = storage.list_records("chat_messages", user_with_history)
    assert len(records) <= DEFAULT_RECORD_LIMIT


def test_an_explicit_limit_is_honoured(user_with_history):
    assert len(storage.list_records("chat_messages", user_with_history, limit=5)) == 5


def test_the_limit_keeps_the_newest_rows(user_with_history):
    """
    Truncating from the wrong end would leave a conversation showing its oldest
    messages and hiding what was just said.
    """
    recent = storage.list_records("chat_messages", user_with_history, limit=5)
    contents = [row["content"] for row in recent]
    assert contents == [f"message {i:03d}" for i in range(35, 40)]


def test_rows_still_arrive_oldest_first(user_with_history):
    """Callers read these as a conversation, so order matters as much as recency."""
    rows = storage.list_records("chat_messages", user_with_history, limit=10)
    assert rows == sorted(rows, key=lambda row: row["content"])


def test_newest_first_is_available_for_callers_that_want_it(user_with_history):
    rows = storage.list_records(
        "chat_messages", user_with_history, limit=3, newest_first=True
    )
    assert [row["content"] for row in rows] == [
        "message 039", "message 038", "message 037",
    ]


def test_limit_none_still_returns_everything(user_with_history):
    """The escape hatch has to work, or callers will route around the limit."""
    assert len(storage.list_records("chat_messages", user_with_history, limit=None)) == 40


def test_one_users_records_are_still_the_only_ones_returned(user_with_history):
    other = f"bounded-{uuid.uuid4().hex[:10]}"
    storage.append("chat_messages", {"user_id": other, "role": "user", "content": "theirs"})

    rows = storage.list_records("chat_messages", user_with_history, limit=None)
    assert all(row["user_id"] == user_with_history for row in rows)


# ── The endpoint ─────────────────────────────────────────────────────────────

def _register(client: TestClient) -> tuple[str, dict]:
    email = f"bounded_{uuid.uuid4().hex[:10]}@example.com"
    resp = client.post(
        "/api/auth/signup",
        json={"email": email, "password": "TestPass123!", "name": "Bounded"},
    )
    body = resp.json()
    client.cookies.clear()
    return body["user"]["id"], {"Authorization": f"Bearer {body['access_token']}"}


def test_chat_history_is_bounded_and_says_so():
    with TestClient(app) as client:
        user_id, headers = _register(client)
        for index in range(12):
            storage.append(
                "chat_messages",
                {"user_id": user_id, "role": "user", "content": f"line {index}"},
            )

        resp = client.get(f"/chat/history/{user_id}?limit=5", headers=headers)
        body = resp.json()

        assert len(body["messages"]) == 5
        assert body["limit"] == 5
        assert body["truncated"] is True, (
            "a silently shortened clinical history is worse than a long one"
        )


def test_chat_history_reports_when_nothing_was_cut():
    with TestClient(app) as client:
        user_id, headers = _register(client)
        storage.append("chat_messages", {"user_id": user_id, "role": "user", "content": "hi"})

        body = client.get(f"/chat/history/{user_id}?limit=50", headers=headers).json()
        assert body["truncated"] is False


def test_an_absurd_limit_is_rejected_rather_than_honoured():
    with TestClient(app) as client:
        user_id, headers = _register(client)
        assert client.get(
            f"/chat/history/{user_id}?limit=100000", headers=headers
        ).status_code == 422


# ── Settings that were declared and never read ───────────────────────────────

def test_the_chat_history_setting_is_actually_used():
    """It configured nothing, so changing it changed nothing."""
    import inspect

    from backend.routers import chat_router

    source = inspect.getsource(chat_router)
    assert "max_chat_history_messages" in source


def test_request_logging_setting_is_actually_used():
    import inspect

    from backend import main

    assert "enable_request_logging" in inspect.getsource(main)


def test_the_removed_setting_is_gone():
    """`storage_path` named a JSON state file this application stopped using."""
    from backend.config import Settings

    assert "storage_path" not in Settings.model_fields


def test_analytics_request_declares_its_field_once():
    """`nutrient_intake` was declared twice; the second shadowed the first."""
    import inspect

    from backend.models import request_models

    source = inspect.getsource(request_models.AnalyticsRequest)
    assert source.count("nutrient_intake:") == 1
