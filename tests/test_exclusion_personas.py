"""
Phase 2.5: no forbidden food reaches any persona, by any path.

The old exclusion test checked the plan with the same matcher the planner
used, so it passed while "eggs" slipped past a vegetarian's "egg" and peanut
reached a peanut-allergic user via budget substitution. These tests check
output against FORBIDDEN word lists written by hand, with plain substring
search, independent of services/food_ontology.py.

Each persona runs through the template week (the path that runs when the LLM
is down) and through the budget substitution step.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.agents.meal_planner import MEAL_KEYS, MealPlannerAgent
from backend.models.request_models import HealthProfile, PreferenceProfile
from backend.services.food_price_service import find_budget_substitute

TARGETS = {"calories": 1900.0, "protein_g": 80.0, "carbs_g": 250.0, "fat_g": 60.0, "water_ml": 2500.0}
PERSONAS = json.loads(
    (Path(__file__).parent / "data" / "exclusion_personas.json").read_text(encoding="utf-8")
)


def _texts(week: list[dict]) -> list[str]:
    out = []
    for day in week:
        for key in MEAL_KEYS:
            meal = day[key]
            if meal.get("unavailable"):
                continue
            out.append(" ".join([meal["name"], *meal["ingredients"]]).lower())
    return out


def _contains(text: str, word: str) -> bool:
    """Plain word search, deliberately independent of the ontology's tokeniser."""
    padded = f" {' '.join(text.replace('-', ' ').replace(',', ' ').split())} "
    return f" {word} " in padded or f" {word}s " in padded or f" {word}es " in padded


@pytest.mark.parametrize("persona", PERSONAS, ids=[p["id"] for p in PERSONAS])
def test_template_week_serves_nothing_forbidden(persona):
    prefs = PreferenceProfile(**persona["preferences"])
    health = HealthProfile(**persona.get("health", {
        "age": 35, "gender": "female", "height_cm": 160, "weight_kg": 58,
        "activity_level": "lightly_active",
    }))
    week = MealPlannerAgent()._fallback_week(TARGETS, prefs, health)
    texts = _texts(week)
    assert texts, "every slot was emptied; the persona needs safe template dishes"
    for text in texts:
        for word in persona["forbidden"]:
            assert not _contains(text, word), f"{persona['id']}: '{word}' served in '{text}'"


@pytest.mark.parametrize("persona", PERSONAS, ids=[p["id"] for p in PERSONAS])
def test_budget_substitutes_never_introduce_a_forbidden_food(persona):
    prefs = PreferenceProfile(**persona["preferences"])
    health = HealthProfile(**persona["health"]) if "health" in persona else None
    # As the planner calls it: with the health profile and a (fasting) day.
    exclusions = MealPlannerAgent.exclusion_terms(prefs, health, "Monday")
    diet = prefs.dietary_preference.value
    for ingredient in ("almond", "cashew", "paneer", "chicken", "ghee", "oats", "nuts",
                       "brown rice", "fish", "cheese", "mutton", "walnut"):
        for budget in ("low", "medium"):
            swapped = find_budget_substitute(ingredient, budget, diet, exclusions).lower()
            if swapped == ingredient:
                continue
            for word in persona["forbidden"]:
                assert not _contains(swapped, word), (
                    f"{persona['id']}: {ingredient} -> {swapped} introduces '{word}'"
                )


def test_vrat_day_still_gets_meals():
    """Fasting rules exclude every ordinary dish; the vrat pool must fill the slots."""
    prefs = PreferenceProfile(dietary_preference="vegetarian", fasting_mode="navratri")
    week = MealPlannerAgent()._fallback_week(TARGETS, prefs)
    for day in week:
        filled = [key for key in MEAL_KEYS if not day[key].get("unavailable")]
        assert len(filled) >= 4, f"{day['day']} has only {filled}"


def test_weekly_vrat_applies_only_on_its_day():
    prefs = PreferenceProfile(dietary_preference="vegetarian", fasting_mode="weekly_vrat",
                              fasting_days=["Monday"])
    week = {day["day"]: day for day in MealPlannerAgent()._fallback_week(TARGETS, prefs)}
    monday = " ".join(_texts([week["Monday"]]))
    tuesday = " ".join(_texts([week["Tuesday"]]))
    assert not _contains(monday, "rice") or "samak rice" in monday
    assert _contains(tuesday, "rice") or _contains(tuesday, "atta") or _contains(tuesday, "roti")


# ── Routes that emit food (2.3) ─────────────────────────────────────────────

def _client_with_profile(auth_user, preferences: dict, health: dict | None = None):
    from fastapi.testclient import TestClient
    from backend.main import app
    from backend.services.storage_service import storage

    client = TestClient(app)
    user_id, headers = auth_user(client)
    storage.upsert_profile(user_id, {
        "health_profile": health or {"age": 35, "gender": "female", "height_cm": 160,
                                     "weight_kg": 58, "activity_level": "lightly_active"},
        "preference_profile": preferences,
    })
    return client, user_id, headers


def test_swap_uses_the_saved_allergies_not_the_request(auth_user):
    client, user_id, headers = _client_with_profile(
        auth_user, {"dietary_preference": "vegetarian", "allergies": ["soy"]})
    # The frontend's old field names, and no allergy in the body at all.
    body = {"user_id": user_id, "day": "Monday", "slot": "breakfast",
            "current_dish": "Poha", "diet_type": "vegetarian"}
    alternatives = client.post("/generate-meal-plan/swap-meal", json=body, headers=headers).json()["alternatives"]
    assert alternatives
    for alt in alternatives:
        text = " ".join([alt["name"], *alt["ingredients"]]).lower()
        assert "soy" not in text and "soya" not in text, alt["name"]


def test_swap_respects_jain_rules(auth_user):
    client, user_id, headers = _client_with_profile(auth_user, {"dietary_preference": "jain"})
    body = {"user_id": user_id, "meal_slot": "lunch", "current_dish_name": "Dal rice"}
    for alt in client.post("/generate-meal-plan/swap-meal", json=body, headers=headers).json()["alternatives"]:
        text = " ".join([alt["name"], *alt["ingredients"]]).lower()
        for word in ("onion", "garlic", "potato", "aloo", "carrot", "ginger"):
            assert not _contains(text, word), (alt["name"], word)


def test_swap_alternatives_have_computed_nutrition(auth_user):
    client, user_id, headers = _client_with_profile(auth_user, {"dietary_preference": "vegetarian"})
    body = {"user_id": user_id, "meal_slot": "breakfast", "target_calories": 350}
    for alt in client.post("/generate-meal-plan/swap-meal", json=body, headers=headers).json()["alternatives"]:
        if alt["nutrition_confidence"] != "unavailable":
            assert alt["portions_g"]
            assert abs(alt["calories"] - 350) <= 120


def test_advanced_ckd_swaps_avoid_high_potassium_staples(auth_user):
    client, user_id, headers = _client_with_profile(
        auth_user, {"dietary_preference": "vegetarian"},
        {"age": 60, "gender": "male", "height_cm": 170, "weight_kg": 68,
         "activity_level": "sedentary", "diseases": ["CKD stage 4"]})
    for slot in ("breakfast", "lunch", "dinner"):
        body = {"user_id": user_id, "meal_slot": slot}
        for alt in client.post("/generate-meal-plan/swap-meal", json=body, headers=headers).json()["alternatives"]:
            text = " ".join([alt["name"], *alt["ingredients"]]).lower()
            for word in ("rajma", "chana", "soya", "spinach", "palak", "potato", "banana"):
                assert not _contains(text, word), (alt["name"], word)


def test_recipe_refuses_a_dish_with_an_allergen(auth_user):
    client, user_id, headers = _client_with_profile(
        auth_user, {"dietary_preference": "vegetarian", "allergies": ["peanuts"]})
    body = {"user_id": user_id, "dish_name": "Poha with peanuts", "ingredients": ["poha", "peanut"]}
    result = client.post("/generate-meal-plan/recipe", json=body, headers=headers).json()
    assert result["available"] is False and "peanut" in result["reason"]


def test_substitution_rejects_an_unsafe_suggestion(monkeypatch):
    import asyncio
    from backend.agents.ingredient_validator import IngredientValidatorAgent
    from backend.services import llm_service
    from backend.services.food_ontology import build_exclusions

    async def fake_generate_json(*args, **kwargs):
        return {"original_ingredient": "almond", "substitute": "peanuts", "grocery_alert": False, "note": ""}

    monkeypatch.setattr(llm_service, "generate_json", fake_generate_json)
    plan = {"week": [{"breakfast": {"name": "Oats", "ingredients": ["oats", "almond"]}}]}
    result = asyncio.run(IngredientValidatorAgent().validate(
        plan, ["oats"], {}, build_exclusions(allergies=["peanut"])))
    assert result.substitutions[0].substitute is None
    assert "almond" in result.grocery_additions
