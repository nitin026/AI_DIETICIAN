"""Conversational AI nutrition assistant endpoints."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import AsyncIterator

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from loguru import logger

from backend.config import get_settings
from backend.deps import assert_can_access, current_user_id
from backend.services.rate_limit import limit
from backend.models.request_models import ChatRequest
from backend.models.response_models import ChatResponse
from backend.prompts.chat_prompt import CHAT_SYSTEM, build_chat_prompt
from backend.rag.retriever import retrieve
from backend.services import llm_service
from backend.services.nutrition_service import targets_for_saved_profile
from backend.services import red_flags
from backend.services.answer_guard import guard_answer
from backend.services.user_exclusions import exclusions_for_user
from backend.services.health_warning_service import (
    build_safety_prefix,
    medication_warnings,
    safety_response_needed,
)
from backend.services.language_service import (
    detect_language,
    language_name,
    normalize_hinglish_to_english,
    normalize_language_code,
    translate_text,
)
from backend.services.personalization_service import build_preference_memory
from backend.services.storage_service import storage
from backend.services.quality_control_service import critique_chat_response
from backend.prompts.critic_prompts import build_chat_regeneration_prompt

router = APIRouter(dependencies=[Depends(current_user_id)])


MAX_HISTORY_CHARS = 1200
MAX_GROCERY_ITEMS = 30
MAX_MEAL_PLAN_DAYS = 2
MEAL_CONTEXT_KEYWORDS = (
    "meal",
    "breakfast",
    "lunch",
    "dinner",
    "snack",
    "diet",
    "plan",
    "swap",
    "replace",
    "ingredient",
    "recipe",
    "calorie",
    "calories",
    "macro",
    "protein",
    "carb",
    "fat",
)
GROCERY_CONTEXT_KEYWORDS = (
    "grocery",
    "groceries",
    "shopping",
    "buy",
    "pantry",
    "ingredient",
    "ingredients",
    "list",
    "cost",
    "budget",
)
CLINICAL_KEYWORDS = (
    "hba1c",
    "fbs",
    "fasting",
    "glucose",
    "sugar",
    "diabetes",
    "prediabetes",
    "bp",
    "blood pressure",
    "cholesterol",
    "triglyceride",
    "creatinine",
    "kidney",
    "hemoglobin",
    "anaemia",
    "anemia",
    "tsh",
    "thyroid",
    "vitamin",
    "b12",
    "medicine",
    "medication",
    "drug",
    "dose",
    "metformin",
    "statin",
    "levothyroxine",
    "report",
    "lab",
    "test",
    "safe",
    "warning",
    "dawai",
    "dawa",
    "bimari",
)


def _short_text(value: object, limit: int = MAX_HISTORY_CHARS) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "..."


def _needs_context(message: str, keywords: tuple[str, ...]) -> bool:
    text = message.lower()
    return any(keyword in text for keyword in keywords)


def _compact_meal_plan(meal_plan: dict | None, max_days: int = MAX_MEAL_PLAN_DAYS) -> dict | None:
    """Keep chat context small enough for LLM calls."""
    if not meal_plan:
        return None

    compact_week = []
    for day in meal_plan.get("week", [])[:max_days]:
        compact_day = {"day": day.get("day")}
        for meal_key in ("breakfast", "mid_morning_snack", "lunch", "evening_snack", "dinner"):
            meal = day.get(meal_key, {})
            compact_day[meal_key] = {
                "name": meal.get("name"),
                "calories": meal.get("calories"),
                "protein_g": meal.get("protein_g"),
            }
        compact_week.append(compact_day)

    return {"week": compact_week}


def _compact_grocery_list(grocery_list: dict | None) -> dict | None:
    if not isinstance(grocery_list, dict):
        return grocery_list

    compact: dict = {}
    for key, value in grocery_list.items():
        if isinstance(value, list):
            compact[key] = value[:MAX_GROCERY_ITEMS]
        elif isinstance(value, dict):
            compact[key] = dict(list(value.items())[:MAX_GROCERY_ITEMS])
        else:
            compact[key] = value
    return compact


def _compact_chat_history(messages: list[dict]) -> list[dict]:
    return [
        {
            "role": item.get("role"),
            "content": _short_text(item.get("content")),
        }
        for item in messages
    ]


def _is_clinical_query(message: str, context: dict) -> bool:
    text = message.lower()
    if any(keyword in text for keyword in CLINICAL_KEYWORDS):
        return True
    profile = context.get("health_profile") or {}
    if isinstance(profile, dict) and profile.get("lab_report") and any(word in text for word in ("diet", "meal", "eat", "avoid")):
        return True
    return False


def _compact_lab_report(report: dict | None) -> dict | None:
    if not isinstance(report, dict):
        return None
    biomarkers = {
        key: value
        for key, value in (report.get("biomarkers") or {}).items()
        if value is not None
    }
    return {
        "biomarkers": biomarkers,
        "statuses": report.get("statuses") or {},
        "inferred_conditions": report.get("inferred_conditions") or [],
    } if biomarkers else None


def _build_patient_ehr_context(user_id: str, context: dict, history: list[dict]) -> dict:
    health_profile = context.get("health_profile") or {}
    preference_profile = context.get("preference_profile") or {}
    recent_consultations = [
        {
            "role": item.get("role"),
            "content": _short_text(item.get("content"), 500),
            "created_at": item.get("created_at"),
        }
        for item in history[-8:]
    ]
    return {
        "user_id": user_id,
        "structured_profile": {
            "age": health_profile.get("age") if isinstance(health_profile, dict) else None,
            "gender": health_profile.get("gender") if isinstance(health_profile, dict) else None,
            "height_cm": health_profile.get("height_cm") if isinstance(health_profile, dict) else None,
            "weight_kg": health_profile.get("weight_kg") if isinstance(health_profile, dict) else None,
            "activity_level": health_profile.get("activity_level") if isinstance(health_profile, dict) else None,
            "diseases": health_profile.get("diseases", []) if isinstance(health_profile, dict) else [],
            "medications": health_profile.get("medications", []) if isinstance(health_profile, dict) else [],
            "dietary_preference": preference_profile.get("dietary_preference") if isinstance(preference_profile, dict) else None,
            "regional_cuisine": preference_profile.get("regional_cuisine") if isinstance(preference_profile, dict) else None,
        },
        "latest_lab_report": _compact_lab_report(health_profile.get("lab_report") if isinstance(health_profile, dict) else None),
        "daily_targets": context.get("daily_targets"),
        "recent_consultations": recent_consultations,
        "recent_adherence": context.get("adherence_history", [])[-5:],
    }


def _request_profile_updates(request: ChatRequest) -> dict:
    updates = {}
    if request.health_profile:
        updates["health_profile"] = request.health_profile.model_dump()
    if request.preference_profile:
        updates["preference_profile"] = request.preference_profile.model_dump()
    # daily_targets from the client are not stored: targets are recomputed
    # from the profile (nutrition_service.targets_for_saved_profile).
    if request.meal_plan:
        updates["meal_plan"] = request.meal_plan
    if request.grocery_list:
        updates["grocery_list"] = request.grocery_list
    return updates


def _calculate_today_macros(adherence_records: list[dict], targets: dict | None) -> tuple[dict, dict]:
    from datetime import date
    today_str = date.today().isoformat()
    today_logs = [r for r in adherence_records if str(r.get("date", "")).startswith(today_str)]

    consumed = {
        "calories": sum(float(r.get("calories") or 0) for r in today_logs),
        "protein_g": sum(float(r.get("protein_g") or 0) for r in today_logs),
        "carbs_g": sum(float(r.get("carbs_g") or 0) for r in today_logs),
        "fat_g": sum(float(r.get("fat_g") or 0) for r in today_logs),
        "water_ml": sum(float(r.get("water_ml") or r.get("hydration_ml") or 0) for r in today_logs),
    }

    t = targets or {}
    t_cal = float(t.get("calories") or 0)
    t_prot = float(t.get("protein_g") or 0)
    t_carb = float(t.get("carbs_g") or 0)
    t_fat = float(t.get("fat_g") or 0)

    remaining = {
        "calories": max(0.0, round(t_cal - consumed["calories"], 1)) if t_cal > 0 else 0,
        "protein_g": max(0.0, round(t_prot - consumed["protein_g"], 1)) if t_prot > 0 else 0,
        "carbs_g": max(0.0, round(t_carb - consumed["carbs_g"], 1)) if t_carb > 0 else 0,
        "fat_g": max(0.0, round(t_fat - consumed["fat_g"], 1)) if t_fat > 0 else 0,
    }
    return consumed, remaining


def _context_from_request(request: ChatRequest, user_id: str) -> dict:
    feedback = storage.list_records("meal_feedback", user_id)
    adherence = storage.list_records("adherence_logs", user_id)
    saved_profile = storage.get_profile(user_id)
    profile_updates = _request_profile_updates(request)
    if profile_updates:
        saved_profile = storage.upsert_profile(user_id, profile_updates)

    daily_targets = targets_for_saved_profile(saved_profile) or saved_profile.get("daily_targets")
    consumed, remaining = _calculate_today_macros(adherence, daily_targets)

    include_meal_plan = bool(request.meal_plan) or _needs_context(request.message, MEAL_CONTEXT_KEYWORDS)
    include_grocery_list = bool(request.grocery_list) or _needs_context(request.message, GROCERY_CONTEXT_KEYWORDS)

    profile_context = {
        "health_profile": saved_profile.get("health_profile"),
        "preference_profile": saved_profile.get("preference_profile"),
        "daily_targets": daily_targets,
        "today_consumed": consumed,
        "today_remaining": remaining,
        "meal_plan": (
            _compact_meal_plan(request.meal_plan or saved_profile.get("meal_plan"))
            if include_meal_plan
            else None
        ),
        "grocery_list": (
            _compact_grocery_list(request.grocery_list or saved_profile.get("grocery_list"))
            if include_grocery_list
            else None
        ),
        "feedback_memory": build_preference_memory(feedback),
        "adherence_history": adherence[-10:],
    }

    return profile_context


@dataclass
class _ChatTurn:
    """
    Everything one reply needs, prepared before the model is called.

    Split out so the streaming endpoint can do the preparation, start the
    model, and forward text as it arrives. Previously the only entry point ran
    preparation and generation to completion together, which left /chat/stream
    no choice but to animate a finished string.
    """

    user_id: str
    user_context: dict
    detected_language: str
    english_message: str
    prompt: str
    task: str
    warnings: list[str]
    exclusions: object = None
    sources: list = None

    def warning_prefix(self) -> str:
        if not self.warnings:
            return ""
        return "**Health warning:** " + " ".join(self.warnings) + "\n\n"


async def _prepare_turn(request: ChatRequest, user_id: str) -> _ChatTurn:
    """Everything up to the model call: language, history, retrieval, prompt."""
    user_context = _context_from_request(request, user_id)
    detected_language = normalize_language_code(request.preferred_language) or detect_language(request.message)
    # The message is translated to English only for retrieval and routing:
    # the guideline index is English. The model replies in the user's own
    # language directly, so the answer is no longer translated afterwards
    # (one fewer model call, and non-English replies can stream).
    english_message = (
        await translate_text(request.message, "en", detected_language)
        if detected_language not in ("en", "hinglish")
        else request.message
    )
    rag_message = normalize_hinglish_to_english(english_message)

    # What this user must never be offered, and the clinical rules' findings,
    # so the coach respects the same limits as the meal planner.
    exclusions = exclusions_for_user(user_id)
    user_context["never_serve"] = sorted({rule[2] for rule in exclusions.rules})
    user_context["safety_findings"] = _safety_findings(user_context.get("health_profile"))

    # History is read BEFORE the new message is stored. It used to be read
    # after, so the current message appeared twice in the prompt.
    history = storage.list_records(
        "chat_messages", user_id, limit=get_settings().max_chat_history_messages
    )[-6:]
    storage.append(
        "chat_messages",
        {"user_id": user_id, "role": "user", "content": request.message},
    )
    compact_history = _compact_chat_history(history)

    health_profile = user_context.get("health_profile") or {}
    medications = health_profile.get("medications", []) if isinstance(health_profile, dict) else []

    warnings = medication_warnings(medications)
    if safety_response_needed(rag_message):
        warnings.append(
            "Please involve your clinician before changing medicines, fasting, or using extreme diets."
        )

    # The question alone. A fixed tail ("Indian nutrition ICMR-NIN diet
    # disease meal planning biomarkers medicines") was appended to every query
    # and pulled every search towards the same generic passages.
    icmr_context = retrieve(rag_message, k=4)

    prompt = build_chat_prompt(
        message=request.message,
        user_context=user_context,
        chat_history=compact_history,
        icmr_context=icmr_context,
        safety_prefix=build_safety_prefix(medications),
        reply_language=detected_language,
    )

    task = "clinical" if _is_clinical_query(rag_message, user_context) else "chat"

    return _ChatTurn(
        user_id=user_id,
        user_context=user_context,
        detected_language=detected_language,
        english_message=english_message,
        prompt=prompt,
        task=task,
        warnings=warnings,
        exclusions=exclusions,
        sources=_sources(icmr_context),
    )


def _sources(passages: list[dict]) -> list[dict]:
    """The passages given to the model, numbered as the prompt numbers them."""
    return [
        {
            "ref": number,
            "doc": item.get("source_title") or "ICMR-NIN Dietary Guidelines for Indians 2024",
            "page": item.get("page"),
            "snippet": (item.get("text") or "")[:240],
        }
        for number, item in enumerate(passages, start=1)
    ]


def _safety_findings(health: dict | None) -> list[str]:
    if not isinstance(health, dict):
        return []
    try:
        from backend.models.request_models import HealthProfile
        from backend.services.safety_gate import assess_profile

        return [finding.message for finding in assess_profile(HealthProfile(**health)).findings]
    except Exception:  # noqa: BLE001 - a partial profile has no findings to add
        return []


async def _generate_answer(turn: _ChatTurn) -> str:
    """The model's reply, in English, with no warnings or translation yet."""
    try:
        return await llm_service.generate(turn.prompt, system=CHAT_SYSTEM, task=turn.task)
    except Exception as exc:
        logger.warning(
            "Primary LLM task '{}' failed ({}); falling back to chat task.", turn.task, exc
        )
        try:
            return await llm_service.generate(turn.prompt, system=CHAT_SYSTEM, task="chat")
        except Exception as exc2:
            logger.error("Fallback LLM call failed: {}", exc2)
            return ""


async def _finish_turn(turn: _ChatTurn, body: str) -> ChatResponse:
    """Add the warnings, translate if needed, persist, and shape the response."""
    if not body or not body.strip():
        body = "AI Coach is temporarily unavailable. Please try again in a moment."

    guarded = guard_answer(body, turn.exclusions)
    if guarded.changed:
        logger.warning(
            "Answer guard edited a reply for {}: {} medicine instruction(s), foods {}, {} claim(s)",
            turn.user_id, guarded.removed_medicine, guarded.removed_foods, guarded.removed_claims,
        )
    answer = turn.warning_prefix() + guarded.text

    saved = storage.append(
        "chat_messages",
        {"user_id": turn.user_id, "role": "assistant", "content": answer},
    )

    return ChatResponse(
        user_id=turn.user_id,
        message_id=saved["id"],
        answer=answer,
        warnings=turn.warnings,
        suggested_actions=[
            "Regenerate this meal",
            "Explain why this meal fits me",
            "Make it cheaper",
            "Reduce sodium",
            "Increase protein",
        ],
        detected_language=turn.detected_language,
        english_message=(
            turn.english_message if turn.detected_language != "en" else None
        ),
        sources=turn.sources or [],
    )


def _red_flag_reply(request: ChatRequest, user_id: str) -> ChatResponse | None:
    """
    Emergencies and crises are answered without the model.

    Chest pain, a glucose of 45, "I want to die", purging -- these used to be
    sent to the LLM and its answer streamed back. They now get the fixed
    message for the category with Indian emergency numbers, and a high-risk
    record that puts the patient at the top of the clinician's dashboard.
    """
    language = normalize_language_code(request.preferred_language) or detect_language(request.message)
    flag = red_flags.screen(request.message, language)
    if flag is None:
        return None
    logger.warning("Red flag '{}' in chat for user {}", flag.category, user_id)
    from backend.services import audit_service

    audit_service.record("safety.red_flag", actor_id=user_id, subject_user_id=user_id,
                         detail={"category": flag.category, "severity": flag.severity, "source": "chat"})
    storage.append("chat_messages", {"user_id": user_id, "role": "user", "content": request.message})
    saved = storage.append(
        "chat_messages", {"user_id": user_id, "role": "assistant", "content": flag.message}
    )
    storage.append("communication_messages", {
        "user_id": user_id,
        "channel": "in_app",
        "direction": "inbound",
        "message_type": "freeform",
        "content": request.message,
        "status": "flagged",
        "provider": "in_app_chat",
        "intent": f"red_flag:{flag.category}",
        "risk_level": "high",
        "metadata": {"source": "chat", "severity": flag.severity, "requires_human_review": True},
    })
    return ChatResponse(
        user_id=user_id,
        message_id=saved["id"],
        answer=flag.message,
        warnings=[flag.message],
        suggested_actions=[],
        detected_language=language,
        red_flag=flag.as_dict(),
    )


AI_OFF_MESSAGE = (
    "The AI coach is switched off in your privacy settings, so this question was not sent to an AI provider. You can turn it on in Settings, or use “Ask a dietitian” to reach the clinic team."
)


def _ai_off_reply(request: ChatRequest, user_id: str) -> ChatResponse | None:
    """No model call when the user has refused AI processing (DPDP consent)."""
    from backend.services import consent_service

    if consent_service.has(user_id, "ai_processing"):
        return None
    return ChatResponse(user_id=user_id, message_id="", answer=AI_OFF_MESSAGE,
                        warnings=[], suggested_actions=[], detected_language="en")


async def _answer(request: ChatRequest, user_id: str) -> ChatResponse:
    # Emergencies are answered by fixed rules, so they work with AI switched off.
    flagged = _red_flag_reply(request, user_id)
    if flagged is not None:
        return flagged
    ai_off = _ai_off_reply(request, user_id)
    if ai_off is not None:
        return ai_off
    turn = await _prepare_turn(request, user_id)
    return await _finish_turn(turn, await _generate_answer(turn))


@router.post("", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    auth_id: str = limit("chat"),
) -> ChatResponse:
    return await _answer(request, assert_can_access(request.user_id, auth_id))


def sse(event: str, payload: dict) -> str:
    """
    One server-sent event, framed so that the content cannot break the frame.

    The previous version emitted `f"data: {token} \\n\\n"` over
    `answer.split(" ")`. Any token containing a newline — every markdown list
    item, every paragraph break — terminated its own frame early and left the
    remainder of the text sitting on the wire as an unparseable line. One
    ordinary answer produced 71 malformed lines. The newlines were also lost
    from the reconstructed text, and a trailing space was added to every
    token.

    JSON-encoding the payload removes the whole class of problem: the encoded
    form contains no raw newline, so one event is always exactly one frame,
    whatever the model writes.
    """
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/stream")
async def chat_stream(
    request: ChatRequest,
    auth_id: str = limit("chat"),
) -> StreamingResponse:
    """
    Stream the assistant's reply as the model writes it.

    This used to call `_answer()` to completion and *then* dribble the
    finished string out one word at a time with a 10 ms sleep between words.
    Time to first token was the full generation time, and the animation added
    three more seconds to a 300-word answer — the endpoint was strictly slower
    than the non-streaming one, for a progress bar.

    Two things genuinely cannot be streamed, and the response says which
    applies rather than faking it:

      * a reply that has to be translated, because translation needs the
        whole text before it can start;
      * a provider with no incremental API.

    In both cases the answer arrives as one piece, with `streamed: false` in
    the opening `meta` event.
    """
    owner = assert_can_access(request.user_id, auth_id)

    async def event_stream() -> AsyncIterator[str]:
        flagged = _red_flag_reply(request, owner)
        if flagged is not None:
            yield sse("meta", {"streamed": False, "detected_language": flagged.detected_language,
                               "warnings": flagged.warnings, "red_flag": flagged.red_flag})
            yield sse("delta", {"text": flagged.answer})
            yield sse("done", {"message_id": flagged.message_id, "complete": True})
            return
        ai_off = _ai_off_reply(request, owner)
        if ai_off is not None:
            yield sse("meta", {"streamed": False, "detected_language": "en", "warnings": []})
            yield sse("delta", {"text": ai_off.answer})
            yield sse("done", {"message_id": None, "complete": True})
            return
        try:
            turn = await _prepare_turn(request, owner)
        except Exception as exc:
            logger.error("Chat stream failed before generation: {}", exc)
            yield sse("error", {"message": "Unable to start this reply. Please try again."})
            return

        # The model now replies in the user's language, so nothing needs
        # translating afterwards and every language can stream.
        can_stream = llm_service.supports_streaming(task=turn.task)
        yield sse("meta", {
            "streamed": can_stream,
            "detected_language": turn.detected_language,
            "warnings": turn.warnings,
        })

        if can_stream:
            # Warnings are known before the model is called and are prepended
            # to the stored message, so they go out first. The concatenated
            # deltas then match what is saved, character for character.
            prefix = turn.warning_prefix()
            if prefix:
                yield sse("delta", {"text": prefix})

            body = ""
            try:
                async for piece in llm_service.stream(
                    turn.prompt, system=CHAT_SYSTEM, task=turn.task
                ):
                    body += piece
                    yield sse("delta", {"text": piece})
            except Exception as exc:
                if body:
                    # Text is already on the wire and cannot be un-sent, so a
                    # retry would replay part of the answer. Say it was cut.
                    logger.error("Chat stream broke mid-answer: {}", exc)
                    yield sse("error", {"message": "The reply was cut short."})
                    yield sse("done", {"message_id": None, "complete": False})
                    return
                logger.warning("Streaming failed before any output ({}); falling back.", exc)

            if not body:
                body = await _generate_answer(turn)
                yield sse("delta", {"text": body})

            response = await _finish_turn(turn, body)
            # Streamed text cannot be un-sent. If the guard edited the answer,
            # the client is told to replace what it showed with the stored text.
            if response.answer != turn.warning_prefix() + body:
                yield sse("replace", {"text": response.answer})
        else:
            # The reply needs translating, or the provider has no incremental
            # API. Either way it exists only once it is complete, so it is
            # sent as one piece -- already translated, warnings included.
            response = await _finish_turn(turn, await _generate_answer(turn))
            yield sse("delta", {"text": response.answer})

        yield sse("done", {"message_id": response.message_id, "complete": True,
                           "sources": response.sources})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/history/{user_id}")
async def chat_history(
    user_id: str,
    limit: int = Query(default=200, ge=1, le=1000),
    auth_id: str = Depends(current_user_id),
) -> dict:
    """
    The most recent messages in this conversation, oldest first.

    This used to return every message the account had ever sent, with no bound
    at all. `limit` says how many, and `truncated` says whether there are more
    -- a silently shortened history in a clinical conversation is worse than a
    long one.
    """
    owner = assert_can_access(user_id, auth_id)
    messages = storage.list_records("chat_messages", owner, limit=limit)
    return {
        "messages": messages,
        "limit": limit,
        "truncated": len(messages) == limit,
    }
