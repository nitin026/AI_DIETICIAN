"""
tests/test_canned_features.py
=============================

Regression tests for audit item 17: two features that presented a fixed value
as though it were a computed one.

**The voice assistant.** `answer_for_intent(intent, risk_level, transcript)`
took the caller's words as a parameter and never referred to them. Every
question of a given intent got the same sentence, so someone asking "can I eat
mango with diabetes?" was told "for a balanced Indian meal, combine protein,
vegetables, controlled carbs, and limited oil" — a real sentence that does not
answer the question and was never meant to.

Replies that report what the system *did* — a callback logged, an adherence
entry recorded, a high-risk escalation — are still fixed strings, and should be.
The distinction between the two is the fix.

**The glucose simulation.** `sequenced_reduction = 0.34` applied a flat 34%
peak reduction to every meal and every person, and the chart presented it as a
personalised simulation. You cannot eat vegetables first if the meal has no
vegetables.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.services import voice_assistant_service as voice
from backend.services.metabolic_service import simulate_glucose_curve


# ── The voice assistant answers the question it was asked ────────────────────

@pytest.fixture
def model_replies(monkeypatch):
    """Capture the prompt and return a recognisable answer."""
    seen: dict = {}

    async def _generate(prompt, system="", *, task=None, provider=None):
        seen["prompt"] = prompt
        seen["system"] = system
        return "Mango is fine in a small portion after a meal, not on its own."

    monkeypatch.setattr(voice.llm_service, "generate", _generate)
    monkeypatch.setattr(voice, "retrieve", lambda *a, **k: [])
    return seen


def test_a_nutrition_question_reaches_the_model(model_replies):
    answer = asyncio.run(
        voice.answer_for_intent("general_nutrition_question", "low",
                                "can I eat mango with diabetes")
    )
    assert "mango" in model_replies["prompt"].lower(), (
        "the transcript never reached the model — this is the original defect"
    )
    assert answer.startswith("Mango is fine")


def test_two_different_questions_get_two_different_answers(monkeypatch):
    async def _echo(prompt, system="", *, task=None, provider=None):
        return f"answer to: {prompt.splitlines()[0]}"

    monkeypatch.setattr(voice.llm_service, "generate", _echo)
    monkeypatch.setattr(voice, "retrieve", lambda *a, **k: [])

    first = asyncio.run(voice.answer_for_intent("meal_question", "low", "what about idli"))
    second = asyncio.run(voice.answer_for_intent("meal_question", "low", "what about poha"))
    assert first != second


def test_the_spoken_reply_is_not_written_as_markdown(model_replies):
    asyncio.run(voice.answer_for_intent("meal_question", "low", "what should I eat"))
    system = model_replies["system"].lower()
    assert "no markdown" in system and "read aloud" in system


def test_retrieved_guidelines_are_given_to_the_model(monkeypatch):
    captured: dict = {}

    async def _generate(prompt, system="", *, task=None, provider=None):
        captured["prompt"] = prompt
        return "ok"

    monkeypatch.setattr(voice.llm_service, "generate", _generate)
    monkeypatch.setattr(
        voice, "retrieve",
        lambda *a, **k: [{"text": "Pulses should be eaten with cereals.", "page": 75}],
    )
    asyncio.run(voice.answer_for_intent("meal_question", "low", "protein sources"))
    assert "Pulses should be eaten with cereals." in captured["prompt"]


# ── Procedural replies stay fixed, deliberately ──────────────────────────────

@pytest.mark.parametrize("intent", [
    "callback_requested", "adherence_completed", "adherence_skipped",
    "reminder_requested",
])
def test_an_action_report_does_not_call_the_model(intent, monkeypatch):
    """
    "I have logged this as completed" is the right answer and should not vary.
    Sending it to a model would make it slower and less clear, not better.
    """
    async def _must_not_be_called(*a, **k):
        raise AssertionError(f"{intent} should not reach the model")

    monkeypatch.setattr(voice.llm_service, "generate", _must_not_be_called)
    answer = asyncio.run(voice.answer_for_intent(intent, "low", "done"))
    assert answer == voice.PROCEDURAL_ANSWERS[intent]


def test_high_risk_escalates_without_asking_a_model(monkeypatch):
    async def _must_not_be_called(*a, **k):
        raise AssertionError("a high-risk turn must not depend on the model")

    monkeypatch.setattr(voice.llm_service, "generate", _must_not_be_called)
    answer = asyncio.run(
        voice.answer_for_intent("meal_question", "high", "I feel faint and my sugar is 40")
    )
    assert "emergency" in answer.lower()


def test_an_unreachable_model_says_it_did_not_answer(monkeypatch):
    """Falling back to a generic sentence is how the defect looked in the first place."""
    async def _fail(*a, **k):
        raise RuntimeError("provider down")

    monkeypatch.setattr(voice.llm_service, "generate", _fail)
    monkeypatch.setattr(voice, "retrieve", lambda *a, **k: [])

    answer = asyncio.run(voice.answer_for_intent("meal_question", "low", "what about rice"))
    assert answer == voice.UNAVAILABLE_ANSWER
    assert "not answered" in answer.lower()


def test_the_transcript_records_whether_the_question_was_answered(monkeypatch):
    async def _generate(prompt, system="", *, task=None, provider=None):
        return "Eat the salad first."

    monkeypatch.setattr(voice.llm_service, "generate", _generate)
    monkeypatch.setattr(voice, "retrieve", lambda *a, **k: [])

    answered = asyncio.run(voice.handle_voice_query({
        "user_id": "voice-test-user", "transcript": "what should I eat for lunch",
    }))
    logged = asyncio.run(voice.handle_voice_query({
        "user_id": "voice-test-user", "transcript": "done, I finished my lunch",
    }))

    assert answered["answer_source"] == "model"
    assert answered["answered_by_model"] is True
    assert logged["answer_source"] == "procedural"
    assert logged["answered_by_model"] is False


# ── The glucose model reflects the meal ──────────────────────────────────────

BALANCED = dict(carbs_g=55.0, fiber_g=9.0, protein_g=18.0, fat_g=12.0)
CARB_ONLY = dict(carbs_g=90.0, fiber_g=1.0, protein_g=4.0, fat_g=3.0)


def test_a_meal_with_nothing_to_eat_first_gets_almost_no_benefit():
    """The defect, stated directly: 34% was applied to this meal too."""
    result = simulate_glucose_curve(
        **CARB_ONLY, fasting_glucose_mg_dl=95.0, has_diabetes=True
    )
    reduction = result["model_assumptions"]["sequencing_peak_reduction"]
    assert reduction < 0.15, (
        f"a plate with no vegetables and no protein still claims {reduction:.0%}"
    )


def test_a_balanced_meal_gets_a_benefit_in_the_published_range():
    result = simulate_glucose_curve(
        **BALANCED, fasting_glucose_mg_dl=95.0, has_diabetes=True
    )
    reduction = result["model_assumptions"]["sequencing_peak_reduction"]
    assert 0.20 <= reduction <= 0.40


def test_the_benefit_is_smaller_without_impaired_glucose_tolerance():
    """Every trial finds the effect largest in type 2 diabetes."""
    diabetic = simulate_glucose_curve(**BALANCED, has_diabetes=True)
    normal = simulate_glucose_curve(**BALANCED)
    assert (
        normal["model_assumptions"]["sequencing_peak_reduction"]
        < diabetic["model_assumptions"]["sequencing_peak_reduction"]
    )


def test_more_fibre_buys_more_benefit():
    low = simulate_glucose_curve(carbs_g=60, fiber_g=1, protein_g=15, fat_g=10, has_diabetes=True)
    high = simulate_glucose_curve(carbs_g=60, fiber_g=10, protein_g=15, fat_g=10, has_diabetes=True)
    assert (
        high["model_assumptions"]["sequencing_peak_reduction"]
        > low["model_assumptions"]["sequencing_peak_reduction"]
    )


def test_the_benefit_never_exceeds_what_the_literature_reports():
    """A model that can claim more than any trial found is not a model."""
    for carbs in (10, 30, 60, 120, 200):
        for fiber in (0, 5, 15, 40):
            result = simulate_glucose_curve(
                carbs_g=carbs, fiber_g=fiber, protein_g=40, fat_g=40, has_diabetes=True
            )
            assert result["model_assumptions"]["sequencing_peak_reduction"] <= 0.40


def test_a_meal_with_no_carbohydrate_has_no_peak_to_flatten():
    result = simulate_glucose_curve(carbs_g=0, fiber_g=3, protein_g=20, fat_g=15)
    assert result["model_assumptions"]["sequencing_peak_reduction"] == 0.0


def test_the_chart_carries_its_own_assumptions_and_disclaimer():
    assumptions = simulate_glucose_curve(**BALANCED)["model_assumptions"]
    assert assumptions["sequencing_reduction_basis"]
    assert "Shukla" in assumptions["citation"]
    assert "not a measurement" in assumptions["disclaimer"]


def test_the_basis_explains_a_poor_result():
    assumptions = simulate_glucose_curve(**CARB_ONLY, has_diabetes=True)["model_assumptions"]
    basis = assumptions["sequencing_reduction_basis"].lower()
    assert "fibre" in basis or "protein" in basis


def test_the_peak_is_still_lower_when_sequencing_helps_at_all():
    result = simulate_glucose_curve(**BALANCED, has_diabetes=True)
    assert result["sequenced_peak_mg_dl"] < result["standard_peak_mg_dl"]
    assert result["time_to_peak_sequenced_min"] >= result["time_to_peak_standard_min"]


def test_a_voice_turn_does_not_hold_the_caller_indefinitely(monkeypatch):
    """
    The shared retry policy is tuned for meal-plan generation, which can afford
    minutes. Measured against the rate-limited provider, an unbounded voice
    call took 134 seconds to fail — on a phone, that is a hang.
    """
    async def _never_returns(*a, **k):
        await asyncio.sleep(30)

    monkeypatch.setattr(voice.llm_service, "generate", _never_returns)
    monkeypatch.setattr(voice, "retrieve", lambda *a, **k: [])
    monkeypatch.setattr(voice, "VOICE_ANSWER_TIMEOUT_SECONDS", 0.05)

    answer = asyncio.run(voice.answer_for_intent("meal_question", "low", "what about rice"))
    assert answer == voice.UNAVAILABLE_ANSWER
