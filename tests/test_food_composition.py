"""
tests/test_food_composition.py
==============================

Regression tests for audit item 6: per-meal nutrition was fabricated.

`_expand_compact_result` assigned `daily_target x fixed_share`
(0.25 / 0.10 / 0.30 / 0.10 / 0.25), so every breakfast in the week reported
482.1 kcal and 24.1 g protein whatever the dish — a paneer paratha and a bowl of
poha produced identical numbers. `daily_totals` was then a copy of the targets,
which made the "within 20% of target" check in `_validate_constraints` compare
the targets against themselves and always pass.

A person counting carbohydrates for diabetes management was counting fiction.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.agents.meal_planner import MEAL_KEYS, MealPlannerAgent
from backend.models.request_models import HealthProfile, PreferenceProfile
from backend.services.food_composition import (
    FOOD_COMPOSITION,
    MIN_RESOLVED_FRACTION,
    estimate_meal_nutrition,
    find_composition,
)

TARGETS = {
    "calories": 1928.2, "protein_g": 96.4, "carbs_g": 244.4,
    "fat_g": 62.8, "fiber_g": 30.0, "water_ml": 2770.0,
}


# ── The table itself ─────────────────────────────────────────────────────────

def test_every_row_is_physically_coherent():
    """
    Atwater: the macros must roughly account for the stated energy.

    Composition tables report *total* carbohydrate, fibre included, so fibre has
    to be taken out of the 4 kcal/g term and counted at ~2 kcal/g instead.
    Skipping that step makes every high-fibre row look wrong — lemon, at 9.3 g
    carbohydrate of which 2.8 g is fibre, appears to be 50% over its 29 kcal.
    """
    for food in FOOD_COMPOSITION:
        if food.kcal == 0:
            continue
        available_carbs = max(food.carbs_g - food.fiber_g, 0.0)
        # IFCT 2017 counts only *soluble* fibre towards energy (8 kJ/g), so
        # for its rows the fibre term is dropped; insoluble fibre dominates in
        # foods like guava, and 2 kcal/g of total fibre overstates them.
        fibre_kcal = 0.0 if food.source.startswith("IFCT") else food.fiber_g * 2
        from_macros = (
            food.protein_g * 4 + available_carbs * 4 + food.fat_g * 9 + fibre_kcal
        )
        # A wide band, deliberately. Published tables use food-specific Atwater
        # factors — citrus and pulses both sit well off the generic 4/4/9 — so a
        # tight bound would fail on correct data. This catches a transposed or
        # mistyped column, which is what it is for.
        assert 0.65 <= from_macros / food.kcal <= 1.4, (
            f"{food.name}: macros imply {from_macros:.0f} kcal but table says {food.kcal}"
        )


def test_no_negative_or_absurd_values():
    for food in FOOD_COMPOSITION:
        assert 0 <= food.kcal <= 950, food.name
        for value in (food.protein_g, food.carbs_g, food.fat_g, food.fiber_g):
            assert 0 <= value <= 100, food.name


@pytest.mark.parametrize("text,expected", [
    ("atta", "atta"),
    ("whole wheat flour", "atta"),
    ("jeera rice", "rice"),
    ("brown rice", "brown rice"),
    ("toor dal", "toor dal"),
    ("moong dal", "moong dal"),
    ("palak", "spinach"),
    ("cumin seeds", "cumin"),
    ("soya chunks", "soy chunks"),
    ("mixed vegetables", "mixed vegetables"),
])
def test_ingredient_resolution(text, expected):
    food = find_composition(text)
    assert food is not None and food.name == expected


def test_specific_aliases_beat_generic_ones():
    """"moong dal" must not resolve to plain "dal"-ish rows by accident."""
    assert find_composition("moong dal").name == "moong dal"
    assert find_composition("chana dal").name == "chana dal"
    assert find_composition("brown rice").name == "brown rice"


def test_unknown_ingredient_returns_none():
    assert find_composition("unobtainium") is None
    assert find_composition("") is None


# ── The solver ───────────────────────────────────────────────────────────────

def test_different_dishes_no_longer_report_identical_macros():
    """The defect, stated directly."""
    paratha = estimate_meal_nutrition(["atta", "paneer", "onion", "coriander", "oil"], 482.1)
    poha = estimate_meal_nutrition(["poha", "peanut", "onion", "oil"], 482.1)

    assert paratha.protein_g != poha.protein_g
    assert paratha.carbs_g != poha.carbs_g
    # Paneer really is the higher-protein, lower-carb option.
    assert paratha.protein_g > poha.protein_g
    assert paratha.carbs_g < poha.carbs_g


def test_energy_lands_on_target_when_the_food_allows():
    result = estimate_meal_nutrition(["atta", "toor dal", "mixed vegetables", "oil"], 500.0)
    assert result.calories == pytest.approx(500.0, abs=2.0)
    assert result.confidence == "computed"


def test_macros_are_internally_consistent_with_the_energy():
    result = estimate_meal_nutrition(["atta", "paneer", "onion", "oil"], 480.0)
    from_macros = result.protein_g * 4 + result.carbs_g * 4 + result.fat_g * 9
    assert 0.75 <= from_macros / result.calories <= 1.25


def test_portions_are_realistic_not_just_arithmetic():
    """
    A 190 kcal snack of cucumber and carrot would need ~600 g of vegetables to
    reach its allocation. Serving caps stop that, and the meal then honestly
    reports the energy it provides.
    """
    result = estimate_meal_nutrition(["cucumber", "carrot", "lemon"], 192.8)
    assert all(grams <= 250.0 for grams in result.portions.values()), result.portions
    assert result.calories < 192.8, "a low-density snack should report its real shortfall"


def test_staple_portions_are_plausible():
    result = estimate_meal_nutrition(["atta", "toor dal", "mixed vegetables", "oil"], 500.0)
    assert 40 <= result.portions["atta"] <= 150, result.portions
    assert result.portions["oil"] <= 25, result.portions


def test_unresolved_ingredients_downgrade_confidence():
    result = estimate_meal_nutrition(["atta", "toor dal", "quinoa-adjacent-mystery", "oil"], 480.0)
    assert result.confidence == "estimated"
    assert "quinoa-adjacent-mystery" in result.unresolved
    assert result.calories is not None


def test_mostly_unresolvable_meal_reports_nothing_rather_than_guessing():
    result = estimate_meal_nutrition(["mystery a", "mystery b", "mystery c", "atta"], 480.0)
    assert result.confidence == "unavailable"
    assert result.calories is None
    assert result.protein_g is None


def test_min_resolved_fraction_is_the_documented_threshold():
    # 3 of 5 resolve = 0.6, exactly at the boundary and therefore acceptable.
    assert MIN_RESOLVED_FRACTION == 0.6
    result = estimate_meal_nutrition(["atta", "toor dal", "oil", "mystery a", "mystery b"], 480.0)
    assert result.confidence == "estimated"


def test_empty_or_zero_target_is_unavailable():
    assert estimate_meal_nutrition([], 480.0).confidence == "unavailable"
    assert estimate_meal_nutrition(["atta"], 0).confidence == "unavailable"


def test_zero_energy_ingredients_cannot_reach_a_target():
    result = estimate_meal_nutrition(["water"], 200.0)
    assert result.confidence == "unavailable"
    assert result.calories is None


# ── Wired into the planner ───────────────────────────────────────────────────

def _plan_offline(monkeypatch, prefs=None):
    from backend.services import llm_service
    import backend.agents.meal_planner as mp

    async def _boom(*a, **k):
        raise RuntimeError("offline")

    async def _no_video(*a, **k):
        return None

    monkeypatch.setattr(llm_service, "generate_json", _boom)
    monkeypatch.setattr(mp, "get_recipe_url", _no_video)
    monkeypatch.setattr(mp, "retrieve", lambda *a, **k: [])

    prefs = prefs or PreferenceProfile(
        allergies=["peanuts"], dietary_preference="vegetarian", pantry_ingredients=[],
        budget="medium", cooking_skill="intermediate", regional_cuisine="North Indian",
    )
    health = HealthProfile(
        age=42, gender="male", height_cm=172, weight_kg=84,
        activity_level="lightly_active", goal="lose_weight",
    )
    return asyncio.run(
        MealPlannerAgent().generate(
            health_profile=health, preference_profile=prefs, daily_targets=TARGETS
        )
    )


def test_a_week_no_longer_reports_the_same_macros_every_day(monkeypatch):
    response = _plan_offline(monkeypatch)
    proteins = {getattr(day, "breakfast").protein_g for day in response.week}
    assert len(proteins) > 1, f"every breakfast still reports the same protein: {proteins}"


def test_daily_totals_are_summed_from_the_meals_not_copied_from_targets(monkeypatch):
    response = _plan_offline(monkeypatch)
    for day in response.week:
        summed = sum(getattr(day, key).calories or 0 for key in MEAL_KEYS)
        assert day.daily_totals.calories == pytest.approx(summed, abs=0.5)
    # And they must not simply equal the prescription, which is what made the
    # old +/-20% check vacuous.
    assert any(
        day.daily_totals.carbs_g != TARGETS["carbs_g"] for day in response.week
    ), "daily_totals still mirrors the targets"


def test_every_meal_carries_portions_and_a_confidence(monkeypatch):
    response = _plan_offline(monkeypatch)
    for day in response.week:
        for key in MEAL_KEYS:
            meal = getattr(day, key)
            if meal.unavailable:
                continue
            assert meal.nutrition_confidence in {"computed", "estimated", "unavailable"}
            if meal.nutrition_confidence != "unavailable":
                assert meal.portions_g, f"{day.day} {key} has no portions"
                assert all(grams > 0 for grams in meal.portions_g.values())


def test_macro_gap_is_reported(monkeypatch):
    """
    The gap between prescription and plan is real and clinically meaningful —
    an Indian vegetarian week portioned to its energy allocation runs
    carbohydrate-heavy. It must be reported, not asserted away.
    """
    response = _plan_offline(monkeypatch)
    gap = response.macro_gap_vs_target

    assert set(gap) >= {"calories", "protein_g", "carbs_g", "fat_g"}
    assert gap["calories"]["percent_of_target"] == pytest.approx(100, abs=15)
    for nutrient, detail in gap.items():
        assert detail["target"] > 0
        assert detail["difference"] == pytest.approx(
            detail["plan_average"] - detail["target"], abs=0.2
        )


def test_two_labels_for_the_same_food_are_not_counted_twice():
    """
    An LLM may list both "atta" and "roti", or "chana" and "chole". Counting
    them separately doubles the staple and tells the user to weigh out the same
    ingredient twice.
    """
    with_duplicate = estimate_meal_nutrition(["atta", "roti", "toor dal", "oil"], 500.0)
    without = estimate_meal_nutrition(["atta", "toor dal", "oil"], 500.0)

    assert "roti" not in with_duplicate.portions
    assert with_duplicate.portions == without.portions
    assert with_duplicate.calories == without.calories
    # A duplicate is understood, not unknown — it must not downgrade confidence.
    assert with_duplicate.confidence == "computed"


# ── IFCT 2017 sourcing (Phase 2.6) ──────────────────────────────────────────

@pytest.mark.parametrize("name, code", [
    ("rice", "A015"), ("atta", "A019"), ("toor dal", "B021"), ("moong dal", "B010"),
    ("spinach", "C033"), ("paneer", "L003"), ("egg", "M001"), ("fish", "S006"),
])
def test_staples_are_sourced_from_ifct(name, code):
    row = next(food for food in FOOD_COMPOSITION if food.name == name)
    assert "IFCT 2017" in row.source and code in row.source


def test_every_row_states_its_source():
    assert all(food.source for food in FOOD_COMPOSITION)


def test_meat_is_raw_not_cooked():
    """USDA *roasted* chicken (239 kcal, 27.3 g protein) was labelled raw."""
    chicken = find_composition("chicken")
    assert chicken.kcal < 200 and chicken.protein_g < 22


def test_raw_milled_rice_matches_ifct():
    rice = find_composition("rice")
    # IFCT 2017 A015: protein 7.94, fat 0.52 g per 100 g.
    assert rice.protein_g == pytest.approx(7.9, abs=0.1)
    assert rice.fat_g == pytest.approx(0.5, abs=0.1)


def test_non_veg_does_not_match_veg():
    assert find_composition("non-veg thali") is None


def test_sitaphal_is_custard_apple_but_sitaphal_sabzi_is_pumpkin():
    assert find_composition("sitaphal").name == "custard apple"
    assert find_composition("sitaphal ki sabzi").name == "pumpkin"


def test_salt_resolves_and_carries_sodium():
    salt = find_composition("salt")
    assert salt is not None and salt.kcal == 0 and salt.micros["sodium_mg"] > 38000


def test_butter_is_not_costed_as_ghee():
    assert find_composition("butter").name == "butter"
    assert find_composition("butter").kcal < find_composition("ghee").kcal


def test_meals_report_household_measures_and_minerals():
    meal = estimate_meal_nutrition(["atta", "toor dal", "ghee", "spinach"], 600)
    assert "roti" in meal.household["atta"]
    assert "tsp" in meal.household["ghee"]
    assert meal.micros["potassium_mg"] > 0
