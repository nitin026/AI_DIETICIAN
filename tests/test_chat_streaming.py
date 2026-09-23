"""
tests/test_chat_streaming.py
============================

Regression tests for audit items 11 and 12.

Item 11 -- the SSE framing was broken. The endpoint emitted

    for token in response.answer.split(" "):
        yield f"data: {token} \\n\\n"

so any token containing a newline closed its own frame early and left the rest
of the text on the wire as an unparseable line. Markdown answers are full of
newlines: one ordinary reply produced 71 malformed lines. The newlines were
also lost from the reassembled text, and every token gained a trailing space.

Item 12 -- the streaming was cosmetic. `_answer()` ran to completion first,
and the finished string was then dribbled out one word at a time with a 10 ms
sleep between words. Time to first token was the full generation time and the
animation *added* about three seconds to a 300-word answer, so the streaming
endpoint was strictly slower than the plain one.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.main import app
from backend.routers import chat_router
from backend.services import llm_service

#: A reply with everything that used to break the framing: blank lines, a
#: markdown list, a colon, and a stray "data:" that must not be read as a field.
MARKDOWN_REPLY = (
    "Here is the plan:\n\n"
    "- Dal and rice at lunch\n"
    "- Two phulkas at dinner\n\n"
    "Note: data: this looks like an SSE field but is body text.\n"
    "Drink water."
)


def parse_sse(raw: str) -> list[tuple[str, str]]:
    """
    Parse a stream the way a client does: split on blank lines, take the
    `event:` and `data:` fields, and reject anything that is not a field.
    """
    events: list[tuple[str, str]] = []
    for frame in raw.split("\n\n"):
        frame = frame.strip("\n")
        if not frame:
            continue
        name, data = "message", []
        for line in frame.split("\n"):
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
            else:
                raise AssertionError(f"malformed SSE line: {line!r}")
        events.append((name, "\n".join(data)))
    return events


@pytest.fixture
def streaming_chat(monkeypatch):
    """Make the model stream MARKDOWN_REPLY in small pieces."""
    async def _stream(prompt, system="", *, task=None, provider=None):
        for i in range(0, len(MARKDOWN_REPLY), 7):
            yield MARKDOWN_REPLY[i:i + 7]

    monkeypatch.setattr(llm_service, "stream", _stream)
    monkeypatch.setattr(llm_service, "supports_streaming", lambda **kw: True)
    monkeypatch.setattr(chat_router, "retrieve", lambda *a, **k: [])


def collect(client, user_id, headers, message="what should I eat for lunch"):
    with client.stream(
        "POST", "/chat/stream",
        json={"user_id": user_id, "message": message},
        headers=headers,
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        return parse_sse("".join(response.iter_text()))


# ── Framing ──────────────────────────────────────────────────────────────────

def test_a_markdown_answer_produces_no_malformed_lines(streaming_chat, auth_user):
    """parse_sse raises on any line that is not a field, which is the point."""
    with TestClient(app) as client:
        user_id, headers = auth_user(client)
        events = collect(client, user_id, headers)
    assert events, "the stream produced nothing"


def test_the_reassembled_text_is_exactly_what_the_model_wrote(streaming_chat, auth_user):
    with TestClient(app) as client:
        user_id, headers = auth_user(client)
        events = collect(client, user_id, headers)

    body = "".join(
        json.loads(data)["text"] for name, data in events if name == "delta"
    )
    assert body == MARKDOWN_REPLY, (
        "newlines or spacing were lost in transit:\n"
        f"expected {MARKDOWN_REPLY!r}\ngot      {body!r}"
    )


def test_newlines_survive_the_round_trip(streaming_chat, auth_user):
    with TestClient(app) as client:
        user_id, headers = auth_user(client)
        events = collect(client, user_id, headers)
    body = "".join(json.loads(d)["text"] for n, d in events if n == "delta")
    assert body.count("\n") == MARKDOWN_REPLY.count("\n")
    assert "\n\n" in body, "paragraph breaks were flattened"


def test_body_text_that_looks_like_an_sse_field_is_not_treated_as_one(streaming_chat, auth_user):
    with TestClient(app) as client:
        user_id, headers = auth_user(client)
        events = collect(client, user_id, headers)
    body = "".join(json.loads(d)["text"] for n, d in events if n == "delta")
    assert "data: this looks like an SSE field" in body


def test_no_trailing_space_is_added_to_tokens(streaming_chat, auth_user):
    """The old format was `f"data: {token} \\n\\n"` -- note the space."""
    with TestClient(app) as client:
        user_id, headers = auth_user(client)
        events = collect(client, user_id, headers)
    body = "".join(json.loads(d)["text"] for n, d in events if n == "delta")
    assert "  " not in body.replace("\n", "")


def test_sse_helper_frames_arbitrary_text_safely():
    frame = chat_router.sse("delta", {"text": "line one\nline two\n\nline three"})
    assert frame.count("\n\n") == 1, "the payload broke out of its own frame"
    assert frame.endswith("\n\n")
    body = frame.split("data: ", 1)[1].rstrip("\n")
    assert json.loads(body)["text"] == "line one\nline two\n\nline three"


# ── Contract ─────────────────────────────────────────────────────────────────

def test_the_stream_opens_with_metadata_and_closes_with_done(streaming_chat, auth_user):
    with TestClient(app) as client:
        user_id, headers = auth_user(client)
        events = collect(client, user_id, headers)

    assert events[0][0] == "meta"
    meta = json.loads(events[0][1])
    assert meta["streamed"] is True
    assert meta["detected_language"] == "en"

    assert events[-1][0] == "done"
    done = json.loads(events[-1][1])
    assert done["complete"] is True
    assert done["message_id"]


def test_the_answer_arrives_in_pieces_not_in_one_lump(streaming_chat, auth_user):
    with TestClient(app) as client:
        user_id, headers = auth_user(client)
        events = collect(client, user_id, headers)
    deltas = [d for n, d in events if n == "delta"]
    assert len(deltas) > 5, f"only {len(deltas)} pieces — this is not streaming"


def test_what_was_streamed_is_what_was_stored(streaming_chat, auth_user):
    """A reader must not be shown one answer and have another saved."""
    from backend.services.storage_service import storage

    with TestClient(app) as client:
        user_id, headers = auth_user(client)
        events = collect(client, user_id, headers)

    streamed = "".join(json.loads(d)["text"] for n, d in events if n == "delta")
    saved = storage.list_records("chat_messages", user_id)
    assistant = [m for m in saved if m["role"] == "assistant"][-1]
    assert assistant["content"] == streamed


# ── Where streaming is not possible, say so ──────────────────────────────────

def test_a_provider_without_an_incremental_api_is_reported_honestly(monkeypatch, auth_user):
    async def _generate(prompt, system="", *, task=None, provider=None):
        return MARKDOWN_REPLY

    monkeypatch.setattr(llm_service, "supports_streaming", lambda **kw: False)
    monkeypatch.setattr(llm_service, "generate", _generate)
    monkeypatch.setattr(chat_router, "retrieve", lambda *a, **k: [])

    with TestClient(app) as client:
        user_id, headers = auth_user(client)
        events = collect(client, user_id, headers)

    assert json.loads(events[0][1])["streamed"] is False
    deltas = [d for n, d in events if n == "delta"]
    assert len(deltas) == 1, "a non-streaming provider must not be faked as streaming"
    assert json.loads(deltas[0])["text"] == MARKDOWN_REPLY


def test_a_broken_stream_says_the_reply_was_cut_short(monkeypatch, auth_user):
    async def _stream(prompt, system="", *, task=None, provider=None):
        yield "The first part of the answer. "
        raise RuntimeError("connection reset")

    monkeypatch.setattr(llm_service, "stream", _stream)
    monkeypatch.setattr(llm_service, "supports_streaming", lambda **kw: True)
    monkeypatch.setattr(chat_router, "retrieve", lambda *a, **k: [])

    with TestClient(app) as client:
        user_id, headers = auth_user(client)
        events = collect(client, user_id, headers)

    names = [n for n, _ in events]
    assert "error" in names
    assert json.loads(events[-1][1])["complete"] is False


def test_a_stream_that_fails_before_any_text_falls_back_quietly(monkeypatch, auth_user):
    async def _stream(prompt, system="", *, task=None, provider=None):
        raise RuntimeError("provider unavailable")
        yield ""  # pragma: no cover  -- makes this an async generator

    async def _generate(prompt, system="", *, task=None, provider=None):
        return "Fallback answer from the non-streaming path."

    monkeypatch.setattr(llm_service, "stream", _stream)
    monkeypatch.setattr(llm_service, "generate", _generate)
    monkeypatch.setattr(llm_service, "supports_streaming", lambda **kw: True)
    monkeypatch.setattr(chat_router, "retrieve", lambda *a, **k: [])

    with TestClient(app) as client:
        user_id, headers = auth_user(client)
        events = collect(client, user_id, headers)

    body = "".join(json.loads(d)["text"] for n, d in events if n == "delta")
    assert body == "Fallback answer from the non-streaming path."
    assert json.loads(events[-1][1])["complete"] is True


# ── The stream is still an authenticated, owned resource ─────────────────────

def test_streaming_requires_authentication():
    with TestClient(app) as client:
        response = client.post("/chat/stream", json={"user_id": "someone", "message": "hi"})
    assert response.status_code == 401


def test_streaming_another_users_chat_is_refused(auth_user):
    with TestClient(app) as client:
        _, headers = auth_user(client)
        response = client.post(
            "/chat/stream",
            json={"user_id": "a-different-user", "message": "hi"},
            headers=headers,
        )
    assert response.status_code == 403


# ── The provider-side stream parser ──────────────────────────────────────────

def test_openai_style_chunks_are_decoded_into_text(monkeypatch):
    lines = [
        'data: {"choices":[{"delta":{"content":"Hello"}}]}',
        "",
        'data: {"choices":[{"delta":{"content":" world"}}]}',
        "data: not json at all",
        'data: {"choices":[]}',
        "data: [DONE]",
        'data: {"choices":[{"delta":{"content":"never reached"}}]}',
    ]
    pieces = asyncio.run(_drain(_fake_openai_stream(monkeypatch, lines)))
    assert "".join(pieces) == "Hello world"


async def _drain(agen) -> list[str]:
    return [piece async for piece in agen]


def _fake_openai_stream(monkeypatch, lines):
    class _Response:
        headers: dict = {}

        def raise_for_status(self):
            return None

        async def aiter_lines(self):
            for line in lines:
                yield line

    class _Stream:
        async def __aenter__(self):
            return _Response()

        async def __aexit__(self, *exc):
            return False

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def stream(self, *a, **k):
            return _Stream()

    monkeypatch.setattr(llm_service.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(llm_service, "_get_groq_key", lambda: "test-key")
    return llm_service._stream_openai_compatible("prompt", "system", "model", "groq")
