"""Voice assistant orchestration for clinic-style nutrition follow-up demos."""
from __future__ import annotations

from typing import Any

import asyncio
import os

from loguru import logger

from backend.deps import UNASSIGNED_USER_ID
from backend.rag.retriever import retrieve
from backend.services import llm_service, red_flags
from backend.services.communication_service import classify_inbound_intent, receive_message, send_message
from backend.services.language_service import detect_language, normalize_hinglish_to_english

MEAL_TERMS = ("breakfast", "lunch", "dinner", "nashta", "khana", "roti", "dal", "rice", "poha", "meal")
SUBSTITUTION_TERMS = ("replace", "instead", "alternative", "swap", "badal", "option")
REMINDER_TERMS = ("remind", "reminder", "yaad", "alarm")
CALLBACK_TERMS = ("doctor", "dietitian", "call", "callback")
ADHERENCE_TERMS = ("done", "completed", "skip", "skipped", "missed", "followed", "nahi", "haan")


def classify_voice_intent(text: str) -> tuple[str, str]:
    base_intent, risk_level = classify_inbound_intent(text)
    if base_intent in {"medical_risk", "callback_requested", "adherence_completed", "adherence_skipped", "alternative_requested", "reminder_requested"}:
        return base_intent, risk_level
    lowered = text.lower()
    if any(term in lowered for term in CALLBACK_TERMS):
        return "callback_requested", "medium"
    if any(term in lowered for term in REMINDER_TERMS):
        return "reminder_requested", "low"
    if any(term in lowered for term in SUBSTITUTION_TERMS):
        return "alternative_requested", "low"
    if any(term in lowered for term in ADHERENCE_TERMS):
        return "adherence_update", "low"
    if any(term in lowered for term in MEAL_TERMS):
        return "meal_question", "low"
    return "general_nutrition_question", "low"


#: Intents whose reply describes something the system just did, or a safety
#: escalation. A fixed sentence is the *right* answer for these -- the caller
#: is being told the outcome of an action, and inventing variety in the wording
#: of "I have logged this" would make it less clear, not more.
PROCEDURAL_ANSWERS: dict[str, str] = {
    "medical_risk": (
        "I am flagging this as high risk. Please contact your doctor or local "
        "emergency service now. I will also mark this conversation for "
        "clinician review."
    ),
    "callback_requested": (
        "I have noted that you want a doctor or dietitian callback. The clinic "
        "team will see this request."
    ),
    "adherence_completed": "I have logged this as completed.",
    "adherence_skipped": (
        "I have logged this as skipped. Your next planned meal is unchanged."
    ),
    "reminder_requested": (
        "I can set a reminder for meals, hydration, supplements or clinic "
        "follow-ups from the communications panel."
    ),
}

#: Intents that are an actual question from the caller. These used to be
#: answered from the same fixed table, which is the defect: someone asking
#: "can I eat mango with diabetes?" was told "for a balanced Indian meal,
#: combine protein, vegetables, controlled carbs, and limited oil" -- a
#: sentence that does not address the question and was never meant to. The
#: transcript was not even read: `answer_for_intent` took it as a parameter
#: and never referred to it.
QUESTION_INTENTS = frozenset({
    "meal_question",
    "alternative_requested",
    "general_nutrition_question",
})

VOICE_SYSTEM = (
    "You are a dietitian answering a question over the phone. Answer in at most "
    "three short sentences, in plain spoken language, with no markdown, no lists "
    "and no headings -- this text is read aloud. Be specific to what was asked. "
    "Use Indian foods and household measures. If the question needs clinical "
    "judgement or a medicine change, say so and say to ask their doctor."
)

#: How long a caller will wait before being told the assistant is unavailable.
#: The shared retry and rate-limit policy is tuned for meal-plan generation,
#: which can afford minutes; a live voice turn cannot. Measured against the
#: rate-limited provider, an unbounded call took 134 seconds to fail.
VOICE_ANSWER_TIMEOUT_SECONDS = float(os.environ.get("VOICE_ANSWER_TIMEOUT", "12"))

#: Said only when the model is unreachable. It states that it is not an answer,
#: rather than standing in for one.
UNAVAILABLE_ANSWER = (
    "I could not reach the nutrition assistant just now, so I have not answered "
    "your question. The clinic team will see this call, or you can try again in "
    "a moment."
)


def procedural_answer(intent: str, risk_level: str) -> str | None:
    """The fixed reply for an intent that reports an action, else None."""
    if risk_level == "high":
        return PROCEDURAL_ANSWERS["medical_risk"]
    return PROCEDURAL_ANSWERS.get(intent)


def _caller_context(user_id: str | None) -> str:
    """
    What a spoken answer must respect about this caller: diet, the never-serve
    list and conditions. Voice answers used to see none of it, so a diabetic
    caller got generic advice and an allergic one could be told to eat the
    allergen. No name or contact details are included.
    """
    if not user_id or user_id == UNASSIGNED_USER_ID:
        return ""
    try:
        from backend.services.user_exclusions import exclusions_for_user, saved_profiles

        health, prefs = saved_profiles(user_id)
        exclusions = exclusions_for_user(user_id)
    except Exception:  # noqa: BLE001 - no profile means no extra context
        return ""
    parts = []
    if prefs is not None:
        parts.append(f"Diet: {prefs.dietary_preference.value}.")
    never = sorted({rule[2] for rule in exclusions.rules})
    if never:
        parts.append("Never suggest: " + ", ".join(never) + ".")
    if health is not None and health.diseases:
        parts.append("Conditions: " + ", ".join(health.diseases) + ".")
    if health is not None and health.pregnant:
        parts.append("The caller is pregnant.")
    return " ".join(parts)


async def answer_for_intent(intent: str, risk_level: str, transcript: str, user_id: str | None = None) -> str:
    """
    The reply to one voice turn.

    Procedural intents get their fixed sentence. Everything else is a real
    question and is answered by the same model and retrieval stack that answers
    the same question typed into the chat box, because a caller who asks about
    their own diet deserves the same answer either way.
    """
    fixed = procedural_answer(intent, risk_level)
    if fixed is not None:
        return fixed

    if intent not in QUESTION_INTENTS:
        return (
            "I can help with meal timing, substitutions, reminders, adherence "
            "updates, and when to escalate to a doctor."
        )

    context = retrieve(f"{transcript} Indian nutrition ICMR-NIN diet", k=3)
    grounding = "\n".join(f"- {passage['text'][:400]}" for passage in context)
    context = _caller_context(user_id)
    prompt = (
        (f"About the caller (respect this): {context}\n\n" if context else "")
        + f"The caller asked: {transcript}\n\n"
        + (f"Relevant guideline extracts:\n{grounding}\n\n" if grounding else "")
        + "Answer the question that was asked, for a spoken reply."
    )
    try:
        answer = await asyncio.wait_for(
            llm_service.generate(prompt, system=VOICE_SYSTEM, task="chat"),
            timeout=VOICE_ANSWER_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        logger.warning(
            "Voice assistant gave up after {}s; the provider's retry budget is "
            "tuned for meal plans, not for someone holding a phone.",
            VOICE_ANSWER_TIMEOUT_SECONDS,
        )
        return UNAVAILABLE_ANSWER
    except Exception as exc:
        logger.warning("Voice assistant could not reach the model: {}", exc)
        return UNAVAILABLE_ANSWER

    answer = (answer or "").strip()
    return answer or UNAVAILABLE_ANSWER


async def handle_voice_query(payload: dict[str, Any]) -> dict[str, Any]:
    user_id = payload.get("user_id", UNASSIGNED_USER_ID)
    transcript = (payload.get("transcript") or payload.get("message") or "").strip()
    if not transcript:
        raise ValueError("Transcript is required.")

    detected_language = payload.get("detected_language") or detect_language(transcript)
    normalized_query = normalize_hinglish_to_english(transcript)
    intent, risk_level = classify_voice_intent(normalized_query)
    # Screened before any model call, on the raw transcript (which may be in
    # Hindi script) and on its normalised form.
    flag = red_flags.screen(transcript) or red_flags.screen(normalized_query)
    if flag is not None:
        intent, risk_level = "medical_risk", "high"
    inbound = receive_message({
        "user_id": user_id,
        "channel": "voice",
        "sender": payload.get("caller") or payload.get("recipient") or "+91XXXXXXXXXX",
        "content": transcript,
        "metadata": {
            "source": "voice_assistant",
            "detected_language": detected_language,
            "normalized_query": normalized_query,
        },
    })
    answer = (flag.message if flag is not None
              else await answer_for_intent(intent, risk_level, normalized_query, user_id))
    answered_by_model = procedural_answer(intent, risk_level) is None and intent in QUESTION_INTENTS
    outbound = send_message({
        "user_id": user_id,
        "channel": "voice",
        "recipient": payload.get("caller") or payload.get("recipient") or "+91XXXXXXXXXX",
        "message_type": "voice_assistant_response",
        "content": answer,
        "metadata": {
            "source": "voice_assistant",
            "intent": intent,
            "risk_level": risk_level,
            "requires_human_review": risk_level in {"medium", "high"},
        },
    })
    return {
        "transcript": transcript,
        "detected_language": detected_language,
        "normalized_query": normalized_query,
        "intent": intent,
        "risk_level": risk_level,
        "answer": answer,
        # Whether this reply addressed the caller's question or merely reported
        # what the system did with the call. They are different things and the
        # transcript reader should not have to guess which one they are seeing.
        "answered_by_model": answered_by_model and answer != UNAVAILABLE_ANSWER,
        "answer_source": (
            "model" if answered_by_model and answer != UNAVAILABLE_ANSWER
            else "unavailable" if answer == UNAVAILABLE_ANSWER
            else "procedural"
        ),
        "requires_human_review": risk_level in {"medium", "high"},
        "inbound_log": inbound,
        "outbound_log": outbound,
    }
