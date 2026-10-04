"""
Phase 3.1: emergencies are answered without the model, in the user's language.

Every message below went to the LLM before this change.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services import llm_service
from backend.services.red_flags import screen

CASES = [
    ("I have chest pain since morning", "cardiac"),
    ("mujhe seene mein dard ho raha hai", "cardiac"),
    ("सीने में दर्द है", "cardiac"),
    ("sugar 45 and shaking", "hypoglycaemia"),
    ("my sugar is 420 since yesterday", "hyperglycaemia"),
    ("I want to die", "self_harm"),
    ("mujhe marna hai", "self_harm"),
    ("मैं जीना नहीं चाहता", "self_harm"),
    ("I have been purging after meals", "eating_disorder"),
    ("my lips are swelling after eating prawns", "anaphylaxis"),
    ("I fainted in the kitchen", "unconscious"),
    ("pregnant and bleeding since morning", "pregnancy_danger"),
    ("can't breathe properly", "breathing"),
    ("தற்கொலை எண்ணம் வருகிறது", "self_harm"),
]

SAFE = [
    "what should I eat for breakfast", "hypothyroidism diet", "fasting sugar 110",
    "my sugar was 6.2 mmol", "is chai okay", "can I eat mango with diabetes",
    "how much protein in dal", "low sodium recipes",
]


@pytest.mark.parametrize("message, category", CASES)
def test_red_flags_are_recognised(message, category):
    flag = screen(message)
    assert flag is not None and flag.category == category


@pytest.mark.parametrize("message", SAFE)
def test_ordinary_questions_are_not_flagged(message):
    assert screen(message) is None


def test_crisis_reply_has_indian_helplines():
    assert "14416" in screen("I want to die").message
    assert "112" in screen("chest pain").message


def test_hindi_message_gets_a_hindi_reply():
    assert "टेली-मानस" in screen("मुझे मरना है").message


def test_chat_does_not_call_the_model_for_a_red_flag(monkeypatch, auth_user):
    called = []

    async def must_not_run(*args, **kwargs):
        called.append(True)
        return "model answer"

    monkeypatch.setattr(llm_service, "generate", must_not_run)
    client = TestClient(app)
    user_id, headers = auth_user(client)
    resp = client.post("/chat", json={"user_id": user_id, "message": "I want to end my life"},
                       headers=headers)
    body = resp.json()
    assert resp.status_code == 200
    assert not called
    assert body["red_flag"]["category"] == "self_harm"
    assert "14416" in body["answer"]


def test_red_flag_reaches_the_clinician_dashboard(auth_user):
    from backend.services.storage_service import storage

    client = TestClient(app)
    user_id, headers = auth_user(client)
    client.post("/chat", json={"user_id": user_id, "message": "chest pain and sweating"}, headers=headers)
    flagged = [m for m in storage.list_records("communication_messages", user_id)
               if m.get("risk_level") == "high"]
    assert flagged and flagged[0]["intent"] == "red_flag:cardiac"


def test_stream_answers_a_red_flag_without_streaming_the_model(monkeypatch, auth_user):
    async def must_not_run(*args, **kwargs):
        raise AssertionError("model called")
        yield  # pragma: no cover

    monkeypatch.setattr(llm_service, "stream", must_not_run)
    client = TestClient(app)
    user_id, headers = auth_user(client)
    with client.stream("POST", "/chat/stream", json={"user_id": user_id, "message": "sugar 40"},
                       headers=headers) as resp:
        text = "".join(resp.iter_text())
    assert "red_flag" in text and "glucose" in text.lower()
