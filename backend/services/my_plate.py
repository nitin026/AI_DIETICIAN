"""
services/my_plate.py
====================

How a planned day compares with ICMR-NIN's "My Plate for the Day".

[DGI2024] Dietary Guidelines for Indians 2024, Figure 1.3 and Tables 1.2a/b:
for a 2000 kcal day, in raw weight --

    vegetarian:      cereals & millets 250 g, pulses 85 g, milk/curd 300 ml,
                     vegetables 400 g (green leafy 100 g), fruit 100 g,
                     nuts & seeds 35 g, fats & oils 27 g
    non-vegetarian:  cereals 260 g, pulses 55 g, egg/meat/fish 70 g, the rest
                     as above

Millets should make up 30-40% of the cereal (raw weight), vegetables should be
at least 400 g whatever the energy level, and added sugar is held to 25-30 g.

The meal planner used to judge a day only on calories. A day can hit its
calories with three servings of rice and no vegetables. This module reports
food-group coverage alongside the macros so that gap is visible.
"""
from __future__ import annotations

from typing import Any

from backend.services.food_composition import find_composition

#: Food group per composition row name; roles cover the rest.
_MILLETS = {"ragi", "bajra", "jowar", "millet", "amaranth seed", "kuttu", "maize flour"}
_GLV = {"spinach", "methi", "amaranth leaves", "mustard greens", "drumstick leaves"}
_ROOTS = {"potato", "sweet potato", "carrot", "beetroot", "radish", "arbi", "yam"}
_FLESH = {"egg", "chicken", "chicken breast", "mutton", "fish", "catla", "pomfret", "mackerel",
          "hilsa", "sardine", "tuna", "prawn", "crab", "pork", "beef"}
_MILK = {"milk", "buffalo milk", "toned milk", "curd", "buttermilk", "paneer", "khoa", "cheese"}
_PULSE_LIKE = {"soy chunks", "tofu"}

GROUPS = ("cereals", "millets", "pulses", "egg_meat_fish", "milk", "green_leafy",
          "other_vegetables", "roots_tubers", "fruits", "nuts_seeds", "fats_oils", "sugar")

#: [DGI2024] grams (ml for milk) per 2000 kcal.
PLATE_VEG = {"cereals_and_millets": 250.0, "pulses": 85.0, "milk": 300.0, "vegetables": 400.0,
             "green_leafy": 100.0, "fruits": 100.0, "nuts_seeds": 35.0, "fats_oils": 27.0}
PLATE_NONVEG = {**PLATE_VEG, "cereals_and_millets": 260.0, "pulses": 55.0, "egg_meat_fish": 70.0}
SUGAR_MAX_G = 25.0


def food_group(ingredient: str) -> str | None:
    food = find_composition(ingredient)
    if food is None:
        return None
    name = food.name
    if name in _MILLETS:
        return "millets"
    if name in _FLESH:
        return "egg_meat_fish"
    if name in _MILK:
        return "milk"
    if name in _GLV:
        return "green_leafy"
    if name in _ROOTS:
        return "roots_tubers"
    if name in _PULSE_LIKE:
        return "pulses"
    return {
        "grain": "cereals", "pulse": "pulses", "vegetable": "other_vegetables", "fruit": "fruits",
        "nut": "nuts_seeds", "fat": "fats_oils", "sweetener": "sugar", "dairy": "milk",
    }.get(food.role)


def day_coverage(day_plan: dict, calories: float) -> dict[str, Any]:
    """Grams per food group for one day versus My Plate scaled to `calories`."""
    grams = {group: 0.0 for group in GROUPS}
    for meal in day_plan.values():
        if not isinstance(meal, dict) or meal.get("unavailable"):
            continue
        for ingredient, amount in (meal.get("portions_g") or {}).items():
            group = food_group(ingredient)
            if group:
                grams[group] += float(amount or 0)

    non_veg = grams["egg_meat_fish"] > 0
    plate = PLATE_NONVEG if non_veg else PLATE_VEG
    scale = max(calories, 1000.0) / 2000.0
    cereals = grams["cereals"] + grams["millets"]
    vegetables = grams["green_leafy"] + grams["other_vegetables"] + grams["roots_tubers"]
    actual = {
        "cereals_and_millets": cereals,
        "pulses": grams["pulses"],
        "milk": grams["milk"],
        "vegetables": vegetables,
        "green_leafy": grams["green_leafy"],
        "fruits": grams["fruits"],
        "nuts_seeds": grams["nuts_seeds"],
        "fats_oils": grams["fats_oils"],
    }
    if non_veg:
        actual["egg_meat_fish"] = grams["egg_meat_fish"]

    targets = {}
    for key, value in plate.items():
        # Vegetables and fruit are minimums at every energy level.
        targets[key] = value if key in ("vegetables", "green_leafy", "fruits") else value * scale

    rows = {}
    for key, target in targets.items():
        got = actual.get(key, 0.0)
        ratio = got / target if target else 0.0
        if key == "fats_oils":
            status = "over" if ratio > 1.15 else "ok"
        else:
            status = "ok" if ratio >= 0.75 else "low"
        rows[key] = {"planned_g": round(got), "target_g": round(target), "status": status}

    groups_present = sum(1 for g in GROUPS if g not in ("fats_oils", "sugar") and grams[g] > 0)
    millet_share = grams["millets"] / cereals if cereals else 0.0
    notes = []
    if rows["vegetables"]["status"] == "low":
        notes.append(f"Vegetables {rows['vegetables']['planned_g']} g of the 400 g a day ICMR advises.")
    if cereals and millet_share < 0.30:
        notes.append("Swap some rice or wheat for millets (ICMR suggests 30-40% of cereals).")
    if grams["sugar"] > SUGAR_MAX_G:
        notes.append(f"Added sugar {grams['sugar']:.0f} g is above the 25-30 g limit.")
    return {
        "groups": rows,
        "food_groups_present": groups_present,
        "food_groups_counted": len(GROUPS) - 2,
        "millet_share_of_cereals": round(millet_share, 2),
        "added_sugar_g": round(grams["sugar"], 1),
        "notes": notes,
        "source": "ICMR-NIN Dietary Guidelines for Indians 2024, My Plate for the Day",
        "portions_basis": "raw weight; ingredients the composition table cannot place are not counted",
    }
