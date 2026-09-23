"""
tests/test_meal_plan_exclusions.py
==================================

Regression tests for audit item 2: the meal-plan fallback bypassed the allergy
and dislike validator.

`_validate_constraints` was only ever called on LLM output. The `except` branch
in `MealPlannerAgent.generate` returned `_fallback_week(...)` straight to the
user — and that branch is what runs whenever the LLM is unavailable, which is
exactly when the safety gate matters. A peanut-allergic user was served
"Poha with peanuts" with HTTP 200 and no warning.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.agents.meal_planner import MEAL_KEYS, MealPlannerAgent
from backend.models.request_models import HealthProfile, PreferenceProfile

TARGETS = {
    "calories": 1928.2,
    "protein_g": 96.4,
    "carbs_g": 244.4,
    "fat_g": 62.8,
    "fiber_g": 30.0,
    "water_ml": 2770.0,
}


def _prefs(**overrides) -> PreferenceProfile:
    base = dict(
        likes=["dal", "paneer"],
        dislikes=["karela", "bhindi"],
        dietary_preference="vegetarian",
        allergies=["peanuts"],
        pantry_ingredients=[],
        budget="medium",
        cooking_skill="intermediate",
        regional_cuisine="North Indian",
    )
    base.update(overrides)
    return PreferenceProfile(**base)


def _health() -> HealthProfile:
    return HealthProfile(
        age=42, gender="male", height_cm=172, weight_kg=84,
        activity_level="lightly_active", goal="lose_weight",
    )


def _all_dishes(week: list[dict]) -> list[tuple[str, list[str]]]:
    return [
        (day[key]["name"], day[key]["ingredients"])
        for day in week
        for key in MEAL_KEYS
    ]


# ── The fallback itself ──────────────────────────────────────────────────────

def test_fallback_week_never_contains_an_allergen():
    agent = MealPlannerAgent()
    prefs = _prefs()
    week = agent._fallback_week(TARGETS, prefs)
    terms = agent.exclusion_terms(prefs)

    for name, ingredients in _all_dishes(week):
        violation = agent.first_violation(name, ingredients, terms)
        assert violation is None, f"fallback served '{name}' containing '{violation}'"


def test_fallback_week_passes_the_same_validator_as_llm_output():
    """The exact assertion that failed before the fix."""
    agent = MealPlannerAgent()
    prefs = _prefs()
    for day in agent._fallback_week(TARGETS, prefs):
        # Exclusion clauses only: the fallback's macros are target-derived, which
        # is audit item 6 and out of scope here.
        terms = agent.exclusion_terms(prefs)
        for key in MEAL_KEYS:
            assert agent.first_violation(day[key]["name"], day[key]["ingredients"], terms) is None


@pytest.mark.parametrize(
    "preference,forbidden",
    [
        ("vegetarian", ["chicken", "fish", "egg", "mutton"]),
        ("vegan", ["chicken", "fish", "egg", "paneer", "curd", "milk", "ghee"]),
        ("eggetarian", ["chicken", "fish", "mutton"]),
    ],
)
def test_fallback_respects_dietary_preference(preference, forbidden):
    agent = MealPlannerAgent()
    prefs = _prefs(dietary_preference=preference, allergies=[], dislikes=[])
    week = agent._fallback_week(TARGETS, prefs)

    blob = " ".join(
        f"{name} {' '.join(ingredients)}" for name, ingredients in _all_dishes(week)
    ).lower()
    for term in forbidden:
        assert term not in blob, f"{preference} plan contained '{term}'"


def test_slot_with_no_safe_candidate_is_emitted_as_unavailable():
    """Exclude enough that some slot cannot be filled — it must be empty, not guessed."""
    agent = MealPlannerAgent()
    # Blanket exclusions that knock out every candidate dish.
    prefs = _prefs(allergies=["rice", "dal", "roti", "wheat", "millet", "oats",
                              "chana", "curd", "vegetable", "fruit", "corn",
                              "makhana", "cucumber", "soup", "buttermilk",
                              "sprouts", "chilla", "khichdi", "pulao", "paratha",
                              "porridge", "dalia", "poha", "toast", "cheela",
                              "bhurji", "masala", "curry", "phulka", "chaat",
                              "kadhi", "sambar", "palak", "rajma", "chole", "soya",
                              "tinda", "lauki", "carrot", "ragi", "jeera", "lemon"])
    week = agent._fallback_week(TARGETS, prefs)
    terms = agent.exclusion_terms(prefs)

    empties = 0
    for day in week:
        for key in MEAL_KEYS:
            meal = day[key]
            if meal.get("unavailable"):
                empties += 1
                assert meal["unavailable_reason"]
                assert meal["ingredients"] == []
                assert meal["calories"] == 0.0
            else:
                assert agent.first_violation(meal["name"], meal["ingredients"], terms) is None

    assert empties > 0, "expected at least one slot to be reported unavailable"


# ── The final gate ───────────────────────────────────────────────────────────

def test_enforce_exclusions_strips_a_violating_meal():
    """Defence in depth: whatever produced the day, nothing excluded may survive."""
    agent = MealPlannerAgent()
    prefs = _prefs()

    day = {
        "day": "Monday",
        "daily_totals": dict(TARGETS),
        **{
            key: {
                "name": "Poha with peanuts" if key == "breakfast" else "Dal and rice",
                "ingredients": ["poha", "peanuts"] if key == "breakfast" else ["dal", "rice"],
                "calories": 400.0, "protein_g": 20.0, "carbs_g": 50.0,
                "fat_g": 10.0, "fiber_g": 5.0, "preparation_time_minutes": 20,
                "difficulty": "easy", "estimated_cost_inr": 20.0,
                "affordability_score": 1.0, "recipe_steps": [],
            }
            for key in MEAL_KEYS
        },
    }

    agent._enforce_exclusions([day], prefs)

    assert day["breakfast"]["unavailable"] is True
    assert "peanuts" in day["breakfast"]["unavailable_reason"]
    assert not day["lunch"].get("unavailable"), "a safe meal must be left alone"


def test_generate_serves_no_allergen_when_the_llm_is_down(monkeypatch):
    """
    End-to-end: force every LLM call to fail, which is what drove the original
    defect, and assert nothing excluded reaches the response.
    """
    from backend.services import llm_service
    from backend.services import youtube_service

    async def _boom(*args, **kwargs):
        raise RuntimeError("provider unavailable")

    async def _no_video(*args, **kwargs):
        return None

    monkeypatch.setattr(llm_service, "generate_json", _boom)
    monkeypatch.setattr(llm_service, "generate", _boom)
    monkeypatch.setattr("backend.agents.meal_planner.get_recipe_url", _no_video)
    monkeypatch.setattr("backend.agents.meal_planner.retrieve", lambda *a, **k: [])

    agent = MealPlannerAgent()
    prefs = _prefs()
    response = asyncio.run(
        agent.generate(
            health_profile=_health(), preference_profile=prefs, daily_targets=TARGETS
        )
    )

    terms = agent.exclusion_terms(prefs)
    for day in response.week:
        for key in MEAL_KEYS:
            meal = getattr(day, key)
            assert agent.first_violation(meal.name, meal.ingredients, terms) is None, (
                f"{day.day} {key}: served '{meal.name}'"
            )


# ── Item 9: degraded output must be distinguishable ──────────────────────────

def _no_llm(monkeypatch):
    from backend.services import llm_service

    async def _boom(*args, **kwargs):
        raise RuntimeError("provider unavailable")

    async def _no_video(*args, **kwargs):
        return None

    monkeypatch.setattr(llm_service, "generate_json", _boom)
    monkeypatch.setattr(llm_service, "generate", _boom)
    monkeypatch.setattr("backend.agents.meal_planner.get_recipe_url", _no_video)
    monkeypatch.setattr("backend.agents.meal_planner.retrieve", lambda *a, **k: [])


def test_a_templated_week_says_so(monkeypatch):
    """
    Before the fix the response had no field distinguishing a fully templated
    week from a personalised one, so a total failure looked like a success.
    """
    _no_llm(monkeypatch)
    agent = MealPlannerAgent()
    response = asyncio.run(
        agent.generate(
            health_profile=_health(), preference_profile=_prefs(), daily_targets=TARGETS
        )
    )

    assert response.degraded is True
    assert len(response.degraded_days) == 7
    assert response.degraded_reason
    assert "7 of 7" in response.degraded_reason
    assert all(day.source == "template" for day in response.week)


def test_rate_limits_are_reported_as_such(monkeypatch):
    """The user-facing reason should name the actual cause, not a generic error."""
    import httpx

    from backend.services import llm_service

    def _429(*args, **kwargs):
        request = httpx.Request("POST", "https://api.groq.com/x")
        raise httpx.HTTPStatusError(
            "rate limited", request=request, response=httpx.Response(429, request=request)
        )

    async def _boom(*args, **kwargs):
        _429()

    async def _no_video(*args, **kwargs):
        return None

    monkeypatch.setattr(llm_service, "generate_json", _boom)
    monkeypatch.setattr("backend.agents.meal_planner.get_recipe_url", _no_video)
    monkeypatch.setattr("backend.agents.meal_planner.retrieve", lambda *a, **k: [])

    agent = MealPlannerAgent()
    response = asyncio.run(
        agent.generate(
            health_profile=_health(), preference_profile=_prefs(), daily_targets=TARGETS
        )
    )
    assert "rate limit" in (response.degraded_reason or "")


def test_unavailable_slots_do_not_inflate_the_day_total(monkeypatch):
    """An emptied slot must not still be credited to the day's macros."""
    _no_llm(monkeypatch)
    agent = MealPlannerAgent()
    # Exclusions broad enough to empty at least one slot.
    prefs = _prefs(allergies=["cucumber", "carrot", "corn", "soup", "buttermilk",
                              "sprouts", "chana", "makhana", "guava", "fruit", "curd", "lemon"])
    response = asyncio.run(
        agent.generate(health_profile=_health(), preference_profile=prefs, daily_targets=TARGETS)
    )

    for day in response.week:
        summed = sum(getattr(day, key).calories for key in MEAL_KEYS)
        assert abs(day.daily_totals.calories - summed) < 0.5, (
            f"{day.day}: totals {day.daily_totals.calories} != sum of meals {summed}"
        )
