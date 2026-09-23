"""
tests/test_substitutions_and_grocery.py
=======================================

Regression tests for audit items 13, 14, 15 and the pricing half of 20.

Item 13 -- budget substitution swapped ingredients and left the dish name
alone, so the plan offered "Paneer Paratha" made of soy chunks and "Oats
porridge with almonds" made of peanuts. For a reader with a peanut allergy that
is not cosmetic.

Item 14 -- `recipe_steps` held a placeholder: "Prepare the listed ingredients
and cook to taste" on the compact path, three lines of generic advice on the
fallback. A field labelled "recipe" containing advice that applies to every
dish ever cooked is worse than an empty one.

Item 15 -- grocery quantities were `count * 100 g`, where count was how many
meals mentioned the ingredient. A week's oil and a week's rice came out at the
same weight if they appeared equally often.

Item 20 -- an ingredient with no catalogue entry was priced at a flat 8.0,
which is indistinguishable from a real price in the same field.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.agents.grocery_agent import GroceryAgent, format_quantity
from backend.agents.meal_planner import MEAL_KEYS, MealPlannerAgent
from backend.models.request_models import HealthProfile, PreferenceProfile
from backend.services.food_composition import FOOD_COMPOSITION
from backend.services.food_price_service import (
    category_for_ingredient,
    estimate_ingredient_cost,
    estimate_meal_cost_detail,
    find_food,
)

TARGETS = {
    "calories": 1928.2, "protein_g": 96.4, "carbs_g": 244.4,
    "fat_g": 62.8, "fiber_g": 30.0, "water_ml": 2770.0,
}


def prefs(**overrides) -> PreferenceProfile:
    base = dict(
        allergies=[], dietary_preference="vegetarian", pantry_ingredients=[],
        budget="low", cooking_skill="intermediate", regional_cuisine="North Indian",
    )
    base.update(overrides)
    return PreferenceProfile(**base)


def plan_offline(monkeypatch, preferences=None):
    from backend.services import llm_service
    import backend.agents.meal_planner as mp

    async def _boom(*a, **k):
        raise RuntimeError("offline")

    async def _no_video(*a, **k):
        return None

    monkeypatch.setattr(llm_service, "generate_json", _boom)
    monkeypatch.setattr(mp, "get_recipe_url", _no_video)
    monkeypatch.setattr(mp, "retrieve", lambda *a, **k: [])

    health = HealthProfile(
        age=42, gender="male", height_cm=172, weight_kg=84,
        activity_level="lightly_active", goal="lose_weight",
    )
    return asyncio.run(
        MealPlannerAgent().generate(
            health_profile=health,
            preference_profile=preferences or prefs(),
            daily_targets=TARGETS,
        )
    )


# ── Item 13: the name must match what is in the dish ─────────────────────────

def test_a_substituted_ingredient_is_renamed_in_the_dish_name():
    """The defect, stated directly."""
    name, ingredients, subs = MealPlannerAgent._apply_budget(
        "Paneer Paratha", ["atta", "paneer", "onion", "oil"], prefs(budget="low")
    )
    assert "paneer" not in name.lower(), f"the name still claims paneer: {name!r}"
    assert "paneer" not in [i.lower() for i in ingredients]
    assert subs and subs[0]["original"] == "paneer"
    assert subs[0]["substitute"] in name.lower() or subs[0]["substitute"] in name


def test_the_swap_is_recorded_not_just_applied():
    """A reader is owed the fact that this is not the dish that was planned."""
    _, _, subs = MealPlannerAgent._apply_budget(
        "Oats porridge with almonds", ["oats", "almonds", "milk"], prefs(budget="low")
    )
    originals = {s["original"] for s in subs}
    assert "almonds" in originals
    for swap in subs:
        assert swap["substitute"] and swap["reason"]


def test_a_dish_whose_name_does_not_mention_the_swap_is_left_alone():
    """Renaming on a guess would be its own kind of wrong."""
    name, ingredients, subs = MealPlannerAgent._apply_budget(
        "Vegetable pulao", ["rice", "mixed vegetables", "almonds", "oil"], prefs(budget="low")
    )
    assert name == "Vegetable pulao"
    assert subs, "the substitution should still have happened"


def test_renaming_matches_whole_words_only():
    """"Dal" must not match inside "Dalia"."""
    assert MealPlannerAgent._rename_for_substitute("Dalia upma", "dal", "moong dal") == "Dalia upma"
    assert MealPlannerAgent._rename_for_substitute("Dal tadka", "dal", "moong dal") == "Moong dal tadka"


def test_renaming_preserves_the_capitalisation_it_replaced():
    assert MealPlannerAgent._rename_for_substitute("Paneer bhurji", "paneer", "tofu") == "Tofu bhurji"
    assert MealPlannerAgent._rename_for_substitute("grilled paneer", "paneer", "tofu") == "grilled tofu"


def test_nothing_is_recorded_when_nothing_was_swapped():
    name, ingredients, subs = MealPlannerAgent._apply_budget(
        "Dal chawal", ["toor dal", "rice", "oil"], prefs(budget="high")
    )
    assert subs == []
    assert name == "Dal chawal"


def test_a_generated_week_never_names_an_ingredient_it_does_not_contain(monkeypatch):
    """The end-to-end version of the same claim."""
    response = plan_offline(monkeypatch, prefs(budget="low"))
    for day in response.week:
        for key in MEAL_KEYS:
            meal = getattr(day, key)
            if meal.unavailable:
                continue
            for swap in meal.substitutions:
                assert swap["original"].lower() not in meal.name.lower(), (
                    f"{day.day} {key}: '{meal.name}' still names "
                    f"'{swap['original']}', which was replaced by "
                    f"'{swap['substitute']}'"
                )


# ── Item 14: no placeholder recipes ──────────────────────────────────────────

PLACEHOLDERS = (
    "prepare the listed ingredients and cook to taste",
    "use minimal oil and salt",
    "cook ingredients fresh and pair with vegetables or salad",
    "adjust portions to match hunger",
)


def test_no_meal_ships_a_placeholder_recipe(monkeypatch):
    response = plan_offline(monkeypatch)
    for day in response.week:
        for key in MEAL_KEYS:
            steps = [s.lower() for s in (getattr(day, key).recipe_steps or [])]
            for step in steps:
                assert not any(p in step for p in PLACEHOLDERS), (
                    f"{day.day} {key} still carries placeholder text: {step!r}"
                )


def test_recipe_steps_are_empty_rather_than_filled_with_advice(monkeypatch):
    """Empty means "not generated", and the UI can offer to fetch them."""
    response = plan_offline(monkeypatch)
    assert all(
        getattr(day, key).recipe_steps == []
        for day in response.week for key in MEAL_KEYS
    )


def test_the_recipe_service_parses_numbered_output():
    from backend.services.recipe_service import parse_steps

    steps = parse_steps(
        "1. Soak the dal for 20 minutes.\n"
        "2) Heat oil and add cumin.\n"
        "- Add onions and cook until golden.\n"
        "\n"
        "Step 4: Simmer for 15 minutes."
    )
    assert steps == [
        "Soak the dal for 20 minutes.",
        "Heat oil and add cumin.",
        "Add onions and cook until golden.",
        "Simmer for 15 minutes.",
    ]


def test_the_recipe_service_says_so_when_it_cannot_generate(monkeypatch):
    from backend.services import recipe_service

    async def _fail(*a, **k):
        raise RuntimeError("provider down")

    monkeypatch.setattr(recipe_service.llm_service, "generate", _fail)
    result = asyncio.run(
        recipe_service.generate_recipe_steps("Dal tadka", ["toor dal", "oil"])
    )
    assert result["available"] is False
    assert result["steps"] == []
    assert result["reason"]


def test_the_recipe_prompt_carries_the_solved_portions():
    from backend.services.recipe_service import build_recipe_prompt

    prompt = build_recipe_prompt(
        "Dal tadka", ["toor dal", "oil"], {"toor dal": 60.0, "oil": 8.0},
        "beginner", "north_indian",
    )
    assert "toor dal: 60 g" in prompt
    assert "oil: 8 g" in prompt


# ── Item 15: quantities that come from the plan ──────────────────────────────

def test_grocery_quantities_are_summed_from_the_plans_portions(monkeypatch):
    response = plan_offline(monkeypatch)
    plan = response.model_dump()
    grocery = GroceryAgent().generate(plan, [])

    expected: dict[str, float] = {}
    for day in plan["week"]:
        for key in MEAL_KEYS:
            for label, grams in (day[key].get("portions_g") or {}).items():
                expected[label.lower()] = expected.get(label.lower(), 0.0) + grams

    by_name = {item.ingredient.lower(): item for item in grocery.items}
    for label, grams in expected.items():
        assert label in by_name, f"{label} is in the plan but not the list"
        assert by_name[label].quantity_g == pytest.approx(grams, abs=0.2)


def test_quantities_differ_by_ingredient_not_by_appearance_count(monkeypatch):
    """A week's oil and a week's staple used to weigh the same."""
    plan = plan_offline(monkeypatch).model_dump()
    grocery = GroceryAgent().generate(plan, [])
    by_name = {item.ingredient.lower(): item for item in grocery.items}

    if "oil" in by_name and "atta" in by_name:
        assert by_name["atta"].quantity_g > by_name["oil"].quantity_g * 3, (
            "a staple and a cooking fat came out at comparable weights"
        )


def test_every_quantity_declares_how_it_was_arrived_at(monkeypatch):
    plan = plan_offline(monkeypatch).model_dump()
    for item in GroceryAgent().generate(plan, []).items:
        assert item.quantity_basis in {"computed", "estimated"}
        assert item.quantity_g and item.quantity_g > 0


def test_pantry_items_are_excluded(monkeypatch):
    plan = plan_offline(monkeypatch).model_dump()
    grocery = GroceryAgent().generate(plan, ["oil", "cumin"])
    names = {item.ingredient.lower() for item in grocery.items}
    assert "oil" not in names and "cumin" not in names


def test_unavailable_meals_contribute_nothing_to_the_list(monkeypatch):
    plan = plan_offline(monkeypatch).model_dump()
    plan["week"][0]["lunch"] = {
        "name": "", "ingredients": ["caviar"], "unavailable": True, "portions_g": {},
    }
    grocery = GroceryAgent().generate(plan, [])
    assert "caviar" not in {item.ingredient.lower() for item in grocery.items}


@pytest.mark.parametrize("grams,expected", [
    (45.0, "45 g"),
    (441.0, "440 g"),
    (1000.0, "1 kg"),
    (2450.0, "2.5 kg"),
])
def test_quantities_are_formatted_for_a_shop(grams, expected):
    assert format_quantity(grams) == expected


# ── Item 20: an unknown price is not a price ─────────────────────────────────

def test_an_uncatalogued_ingredient_has_no_price_rather_than_a_flat_one():
    assert estimate_ingredient_cost("unobtainium") is None
    assert estimate_ingredient_cost("rice") is not None


def test_an_uncatalogued_ingredient_has_no_category_rather_than_general():
    assert category_for_ingredient("unobtainium") is None
    assert category_for_ingredient("rice") == "Grains"


def test_a_meal_cost_reports_how_much_of_the_meal_it_covers():
    detail = estimate_meal_cost_detail(["rice", "toor dal", "unobtainium"])
    assert detail["unpriced_ingredients"] == ["unobtainium"]
    assert detail["coverage"] == pytest.approx(2 / 3, abs=0.01)
    assert detail["cost_inr"] > 0


def test_the_basket_total_says_what_it_excludes(monkeypatch):
    plan = plan_offline(monkeypatch).model_dump()
    plan["week"][0]["lunch"]["ingredients"].append("unobtainium")
    plan["week"][0]["lunch"]["portions_g"]["unobtainium"] = 50.0

    grocery = GroceryAgent().generate(plan, [])
    assert "unobtainium" in grocery.unpriced_items
    assert grocery.priced_item_count == len(grocery.items) - len(grocery.unpriced_items)
    assert any("not in the price catalogue" in note for note in grocery.notes)


def test_the_price_catalogue_covers_the_foods_the_planner_can_use():
    """
    The catalogue held 28 foods against the composition table's 79, so most of
    a week's shopping list had no price — and no budget substitute either,
    because find_budget_substitute returns the ingredient unchanged for
    anything it cannot look up.
    """
    missing = [food.name for food in FOOD_COMPOSITION if not find_food(food.name)]
    assert missing == [], f"no price for: {missing}"


def test_the_two_tables_agree_about_the_same_food():
    """Energy and protein are carried in both; they must not drift apart."""
    for food in FOOD_COMPOSITION:
        priced = find_food(food.name)
        if priced is None or priced.name != food.name:
            continue
        assert priced.calories_per_100g == pytest.approx(food.kcal, rel=0.02), food.name
        assert priced.protein_per_100g == pytest.approx(food.protein_g, abs=0.6), food.name
