"""
agents/grocery_agent.py
=======================

Turns a week of meals into a shopping list.

The quantities used to be invented. Every ingredient got `count * 100 g`, where
count was how many meals mentioned it, capped at "1 kg" above seven — so a
week's cooking oil and a week's rice came out at the same weight if they
appeared in the same number of meals, and nothing in the list had any
connection to how much food the plan actually called for.

Since the meal planner started solving real portions (see
`services/food_composition.py`), those grams exist. The list is now the sum of
them. Where portions are genuinely unavailable — a meal whose ingredients could
not be resolved against the composition table — the old occurrence heuristic is
used and the item says so, rather than presenting a guess and a computation in
the same column without distinguishing them.
"""
from __future__ import annotations

from collections import defaultdict

from loguru import logger

from backend.models.response_models import GroceryItem, GroceryListResponse
from backend.services.food_price_service import category_for_ingredient, estimate_ingredient_cost

MEAL_KEYS = ("breakfast", "mid_morning_snack", "lunch", "evening_snack", "dinner")

#: Shown when an ingredient appears only in meals whose portions could not be
#: computed. A rough per-appearance allowance, clearly labelled as one.
FALLBACK_GRAMS_PER_APPEARANCE = 100.0

#: Above this, a shopping list should talk in kilograms.
KG_THRESHOLD_G = 1000.0


def format_quantity(grams: float) -> str:
    if grams >= KG_THRESHOLD_G:
        return f"{grams / 1000:.1f} kg".replace(".0 kg", " kg")
    if grams >= 100:
        return f"{round(grams / 10) * 10:g} g"
    return f"{grams:.0f} g"


class GroceryAgent:
    """Aggregates a week's ingredients, minus the pantry, into a shopping list."""

    def generate(
        self,
        meal_plan: dict,
        pantry_ingredients: list[str],
    ) -> GroceryListResponse:
        logger.info("GroceryAgent: building grocery list")
        pantry = {p.strip().lower() for p in pantry_ingredients if p.strip()}

        measured: dict[str, float] = defaultdict(float)
        appearances: dict[str, int] = defaultdict(int)
        has_portion: set[str] = set()

        for day_plan in meal_plan.get("week", []):
            for meal_key in MEAL_KEYS:
                meal = day_plan.get(meal_key) or {}
                if meal.get("unavailable"):
                    continue
                portions = meal.get("portions_g") or {}
                for ingredient in meal.get("ingredients", []):
                    clean = str(ingredient).strip().lower()
                    if not clean or clean in pantry:
                        continue
                    appearances[clean] += 1
                    grams = portions.get(ingredient) or portions.get(clean)
                    if grams:
                        measured[clean] += float(grams)
                        has_portion.add(clean)

        items: list[GroceryItem] = []
        total_cost = 0.0
        unpriced: list[str] = []
        estimated_quantities: list[str] = []

        for ingredient in sorted(appearances):
            if ingredient in has_portion:
                grams = measured[ingredient]
                basis = "computed"
            else:
                grams = appearances[ingredient] * FALLBACK_GRAMS_PER_APPEARANCE
                basis = "estimated"
                estimated_quantities.append(ingredient)

            # Price the quantity actually being bought, not a notional serving.
            cost = estimate_ingredient_cost(ingredient, serving_g=grams)
            if cost is None:
                unpriced.append(ingredient)
            else:
                total_cost += cost

            category = category_for_ingredient(ingredient)
            items.append(GroceryItem(
                ingredient=ingredient.title(),
                quantity=format_quantity(grams),
                quantity_g=round(grams, 1),
                quantity_basis=basis,
                estimated_cost_inr=cost,
                category=category or "Uncategorised",
                category_known=category is not None,
            ))

        notes = [
            "Quantities are the sum of the portions in your plan, as dry or raw "
            "weight before cooking.",
            "Prices come from the backend commodity catalogue and will differ "
            "from your local market.",
            "Buy seasonal vegetables and fruits for cost savings.",
        ]
        if estimated_quantities:
            notes.append(
                f"{len(estimated_quantities)} item(s) show a rough allowance rather "
                f"than a computed quantity, because the meals using them could not "
                f"be matched to the composition tables: "
                + ", ".join(sorted(estimated_quantities)[:8])
                + ("…" if len(estimated_quantities) > 8 else "")
            )
        if unpriced:
            notes.append(
                f"{len(unpriced)} item(s) are not in the price catalogue and are "
                f"excluded from the total, so the real basket costs more than the "
                f"figure shown: " + ", ".join(sorted(unpriced)[:8])
                + ("…" if len(unpriced) > 8 else "")
            )

        return GroceryListResponse(
            items=items,
            total_estimated_cost_inr=round(total_cost, 2),
            priced_item_count=len(items) - len(unpriced),
            unpriced_items=sorted(unpriced),
            notes=notes,
        )
