"""
agents/meal_planner.py
Generates a personalized 7-day meal plan with the configured LLM.
"""
from __future__ import annotations

import asyncio
import os
import re

from typing import Callable

from loguru import logger

from backend.models.request_models import HealthProfile, PreferenceProfile
from backend.models.response_models import MealPlanResponse
from backend.prompts.meal_prompt import MEAL_SYSTEM, build_single_day_prompt, build_week_prompt
from backend.rag.retriever import retrieve
from backend.services import llm_service
from backend.services.health_warning_service import medication_warnings
from backend.services.personalization_service import score_meal
from backend.services.food_price_service import (
    budget_limit,
    calculate_meal_affordability,
    estimate_meal_cost,
    food_price_context,
    normalize_ingredient_for_budget,
)
from backend.services.youtube_service import get_recipe_url
from backend.services.quality_control_service import critique_meal_plan
from backend.prompts.critic_prompts import build_meal_plan_regeneration_prompt

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MEAL_KEYS = ("breakfast", "mid_morning_snack", "lunch", "evening_snack", "dinner")


def _meal_plan_concurrency() -> int:
    """How many days to generate at once. 1 restores sequential behaviour."""
    try:
        value = int(os.environ.get("MEAL_PLAN_CONCURRENCY", "3"))
    except ValueError:
        value = 3
    return max(1, min(value, len(DAYS)))


# Recipe links are a nice-to-have side quest: keep them off the critical path
# and off the provider's rate limiter.
RECIPE_LOOKUP_CONCURRENCY = 8


class MealPlannerAgent:
    """Generate a fully LLM-driven week, one day at a time to prevent truncation."""

    async def generate(
        self,
        health_profile: HealthProfile,
        preference_profile: PreferenceProfile,
        daily_targets: dict,
        progress: Callable[[int, int], None] | None = None,
    ) -> MealPlanResponse:
        """
        Build the week.

        Days used to be generated strictly one after another, so the endpoint's
        latency was 7 x (LLM call + up to 2 retries + critique) — minutes.

        Days are now generated in *waves* of `MEAL_PLAN_CONCURRENCY` via
        asyncio.gather. Waves rather than one flat gather because each day is
        prompted with the dishes already used, which is what keeps the week
        varied; days inside a wave can't see each other, but every wave sees
        every earlier wave. Concurrency 3 cuts wall-clock roughly 3x while
        keeping most of the anti-repetition signal. Set MEAL_PLAN_CONCURRENCY=7
        for a single wave (fastest, more repetition risk) or 1 to restore the
        old sequential behaviour.

        The semaphore also protects you from provider rate limits — Groq/Gemini
        free tiers will 429 if all seven days fire at once.
        """
        logger.info("MealPlannerAgent: generating personalized week with configured meal-plan LLM")
        icmr_context = self._retrieve_context(preference_profile)
        pantry = {item.strip().lower() for item in preference_profile.pantry_ingredients}
        provider, _ = llm_service.get_task_model("meal_plan")

        concurrency = _meal_plan_concurrency()
        semaphore = asyncio.Semaphore(concurrency)
        logger.info(f"MealPlannerAgent: generating {len(DAYS)} days at concurrency={concurrency}")

        used_meals: list[str] = []
        used_ingredients: list[str] = []
        generated_days: list[dict] = []
        fallback_week: list[dict] | None = None
        completed = 0

        async def build_day(
            day_number: int,
            day_name: str,
            seen_meals: list[str],
            seen_ingredients: list[str],
        ) -> dict:
            nonlocal fallback_week, completed
            async with semaphore:
                try:
                    day_plan = await self._generate_day(
                        day_name=day_name,
                        day_number=day_number,
                        daily_targets=daily_targets,
                        health_profile=health_profile,
                        preference_profile=preference_profile,
                        icmr_context=icmr_context,
                        used_meals=seen_meals,
                        used_ingredients=seen_ingredients,
                    )
                except Exception as exc:
                    # BioMistral is the local provider: a failure there is a real
                    # error worth surfacing, not a rate limit to paper over.
                    if provider == "biomistral":
                        raise
                    logger.warning(
                        f"LLM day generation failed for {day_name} ({exc}); using deterministic fallback."
                    )
                    if fallback_week is None:
                        fallback_week = self._fallback_week(daily_targets, preference_profile)
                    day_plan = next(d for d in fallback_week if d["day"] == day_name)

            completed += 1
            if progress is not None:
                progress(completed, len(DAYS))
            return day_plan

        indexed_days = list(enumerate(DAYS, start=1))
        for wave_start in range(0, len(indexed_days), concurrency):
            wave = indexed_days[wave_start : wave_start + concurrency]
            # Snapshot history so every day in this wave gets the same context.
            seen_meals = list(used_meals)
            seen_ingredients = list(used_ingredients)

            wave_results = await asyncio.gather(
                *[
                    build_day(day_number, day_name, seen_meals, seen_ingredients)
                    for day_number, day_name in wave
                ]
            )

            for day_plan in wave_results:
                generated_days.append(day_plan)
                for meal_key in MEAL_KEYS:
                    if meal_key in day_plan:
                        used_meals.append(day_plan[meal_key]["name"])
                        used_ingredients.extend(day_plan[meal_key].get("ingredients", []))

        self._log_repeated_dishes(generated_days)

        # ── Post-processing ────────────────────────────────────────────────
        # Recipe lookups for all 35 meals go out in one gather instead of seven
        # sequential five-item gathers.
        lookup_targets = [
            (day_index, meal_key, generated_days[day_index][meal_key]["name"])
            for day_index in range(len(generated_days))
            for meal_key in MEAL_KEYS
        ]
        # Capped: 35 simultaneous recipe lookups would invite a rate limit.
        recipe_semaphore = asyncio.Semaphore(RECIPE_LOOKUP_CONCURRENCY)

        async def lookup(name: str):
            async with recipe_semaphore:
                return await get_recipe_url(name, preference_profile.regional_cuisine)

        urls = await asyncio.gather(
            *[lookup(name) for _, _, name in lookup_targets],
            return_exceptions=True,
        )
        for (day_index, meal_key, _), url in zip(lookup_targets, urls):
            generated_days[day_index][meal_key]["youtube_url"] = None if isinstance(url, BaseException) else url

        week: list[dict] = []
        groceries: dict[str, str] = {}
        for day_plan in generated_days:
            for meal_key in MEAL_KEYS:
                meal = day_plan[meal_key]
                meal["recommendation_score"] = score_meal(
                    meal, {"liked_meals": [], "disliked_meals": []}, daily_targets
                )
                for ingredient in meal["ingredients"]:
                    clean = ingredient.strip()
                    if clean and clean.lower() not in pantry:
                        groceries.setdefault(clean.lower(), "as needed")
            for item in day_plan.pop("grocery_recommendations", []):
                ingredient = item["ingredient"].strip()
                if ingredient:
                    groceries.setdefault(ingredient.lower(), item["quantity"])
            week.append(day_plan)

        return MealPlanResponse(week=week, weekly_grocery_list=groceries)

    @staticmethod
    def _log_repeated_dishes(days: list[dict]) -> None:
        """Concurrent days can't see each other — report collisions for tuning."""
        seen: dict[str, str] = {}
        for day_plan in days:
            for meal_key in MEAL_KEYS:
                name = day_plan.get(meal_key, {}).get("name", "").strip().lower()
                if not name:
                    continue
                if name in seen:
                    logger.info(
                        f"Repeated dish '{name}' ({seen[name]} and {day_plan['day']}) — "
                        "lower MEAL_PLAN_CONCURRENCY for more variety."
                    )
                else:
                    seen[name] = day_plan["day"]

    def _fallback_week(self, daily_targets: dict, preferences: PreferenceProfile) -> list[dict]:
        """Build a safe template week when the hosted LLM is rate-limited or unavailable."""
        vegetarian = preferences.dietary_preference.value in {"vegetarian", "vegan"}
        eggetarian = preferences.dietary_preference.value == "eggetarian"
        regional = preferences.regional_cuisine.lower()
        if "south" in regional or "tamil" in regional or "kerala" in regional:
            base_days = [
                ("Vegetable oats upma", "Sambar rice with cucumber salad", "Ragi dosa with chutney"),
                ("Idli with sambar", "Curd rice with beans poriyal", "Vegetable pongal"),
                ("Ragi porridge with nuts", "Lemon millet rice with dal", "Adai dosa with avial"),
                ("Poha with peanuts", "Brown rice rasam with cabbage poriyal", "Vegetable uttapam"),
                ("Dosa with sambar", "Millet khichdi with curd", "Tomato rice with sprouts salad"),
                ("Vegetable semiya upma", "Rice, dal, and mixed vegetable kootu", "Ragi idli with sambar"),
                ("Pesarattu with chutney", "Curd millet bowl with vegetables", "Vegetable stew with appam"),
            ]
        else:
            base_days = [
                ("Vegetable dalia", "Rajma brown rice with salad", "Phulka with mixed veg and dal"),
                ("Besan chilla with curd", "Chole with millet roti", "Moong dal khichdi with salad"),
                ("Poha with peanuts", "Dal, rice, and bhindi sabzi", "Paneer bhurji with phulka"),
                ("Oats porridge with nuts", "Kadhi with rice and kachumber", "Vegetable pulao with raita"),
                ("Sprouts chaat with toast", "Soya matar curry with roti", "Dal tadka with lauki sabzi"),
                ("Stuffed vegetable paratha with curd", "Sambar millet bowl", "Chana dal with rice"),
                ("Moong dal cheela", "Vegetable khichdi with curd", "Palak dal with phulka"),
            ]
        if not vegetarian and not eggetarian:
            base_days[2] = ("Egg bhurji with roti", "Chicken curry with rice and salad", "Dal with vegetable roti")
            base_days[5] = ("Oats omelette", "Fish curry with rice and salad", "Vegetable dalia")
        elif eggetarian:
            base_days[2] = ("Egg bhurji with roti", base_days[2][1], base_days[2][2])

        return [
            self._fallback_day(day_name, meals, daily_targets, preferences)
            for day_name, meals in zip(DAYS, base_days)
        ]

    def _fallback_day(
        self,
        day_name: str,
        meals: tuple[str, str, str],
        daily_targets: dict,
        preferences: PreferenceProfile,
    ) -> dict:
        calories = float(daily_targets.get("calories") or 1800)
        protein = float(daily_targets.get("protein_g") or 70)
        carbs = float(daily_targets.get("carbs_g") or 230)
        fat = float(daily_targets.get("fat_g") or 55)
        fiber = float(daily_targets.get("fiber_g") or 25)
        water = float(daily_targets.get("water_ml") or 2500)
        specs = {
            "breakfast": (meals[0], 0.25, ["grain or millet", "dal/curd/protein", "seasonal vegetables"]),
            "mid_morning_snack": ("Fruit with roasted chana", 0.10, ["seasonal fruit", "roasted chana"]),
            "lunch": (meals[1], 0.30, ["whole grain or rice", "dal/beans/protein", "salad", "vegetables"]),
            "evening_snack": ("Buttermilk with sprouts chaat", 0.10, ["buttermilk", "sprouts", "lemon", "spices"]),
            "dinner": (meals[2], 0.25, ["whole grain", "dal/protein", "cooked vegetables"]),
        }
        day: dict = {"day": day_name}
        for meal_key, (name, share, ingredients) in specs.items():
            normalized_ingredients = [
                normalize_ingredient_for_budget(item, preferences.budget.value, preferences.dietary_preference.value)
                for item in ingredients
            ]
            estimated_cost = estimate_meal_cost(normalized_ingredients, preferences.regional_cuisine)
            day[meal_key] = {
                "name": name,
                "ingredients": normalized_ingredients,
                "calories": round(calories * share, 1),
                "protein_g": round(protein * share, 1),
                "carbs_g": round(carbs * share, 1),
                "fat_g": round(fat * share, 1),
                "fiber_g": round(fiber * share, 1),
                "preparation_time_minutes": 15 if "snack" in meal_key else 25,
                "difficulty": "easy" if preferences.cooking_skill.value == "beginner" else "moderate",
                "estimated_cost_inr": estimated_cost,
                "affordability_score": calculate_meal_affordability(normalized_ingredients, estimated_cost),
                "recipe_steps": [
                    "Use minimal oil and salt.",
                    "Cook ingredients fresh and pair with vegetables or salad.",
                    "Adjust portions to match hunger and prescribed targets.",
                ],
            }
        day["daily_totals"] = {
            "calories": round(calories, 1),
            "protein_g": round(protein, 1),
            "carbs_g": round(carbs, 1),
            "fat_g": round(fat, 1),
            "fiber_g": round(fiber, 1),
            "water_ml": round(water, 1),
        }
        day["grocery_recommendations"] = []
        return day

    def _retrieve_context(self, preferences: PreferenceProfile) -> list[str]:
        queries = [
            f"{preferences.regional_cuisine} Indian meal pattern",
            f"Indian {preferences.dietary_preference.value} diet recommendations",
            "Indian breakfast lunch dinner snack ICMR guidelines",
        ]
        context: list[str] = []
        for query in queries:
            for item in retrieve(query, k=2):
                context.append(item["text"])
        return list(dict.fromkeys(context))

    async def _generate_day(
        self,
        *,
        day_name: str,
        day_number: int,
        daily_targets: dict,
        health_profile: HealthProfile,
        preference_profile: PreferenceProfile,
        icmr_context: list[str],
        used_meals: list[str],
        used_ingredients: list[str],
    ) -> dict:
        prompt = build_single_day_prompt(
            day_name=day_name,
            day_number=day_number,
            daily_targets=daily_targets,
            health_profile=health_profile.model_dump(mode="json"),
            medication_warnings=medication_warnings(health_profile.medications),
            preference_profile=preference_profile.model_dump(mode="json"),
            price_context=food_price_context(
                preference_profile.budget.value, preference_profile.regional_cuisine
            ),
            used_meals=used_meals,
            icmr_context=icmr_context,
        )
        best_normalized = None
        best_score = -1.0

        for attempt in range(3):
            result = await llm_service.generate_json(
                prompt, system=MEAL_SYSTEM, task="meal_plan"
            )
            
            try:
                normalized = self._normalize_day(result, day_name, daily_targets, preference_profile)
                self._validate_constraints(normalized, preference_profile, daily_targets)
            except ValueError as exc:
                if attempt == 2:
                    if best_normalized:
                        return best_normalized
                    raise
                prompt += f"\nYour previous JSON violated this constraint: {exc}. Regenerate the day correctly."
                continue
                
            critique = await critique_meal_plan(normalized, daily_targets, used_ingredients)
            if critique.score > best_score:
                best_score = critique.score
                best_normalized = normalized
                
            if critique.score >= 8.0:
                return normalized
                
            if attempt == 2:
                return best_normalized
                
            prompt = build_meal_plan_regeneration_prompt(
                original_prompt=prompt,
                missing=critique.missing_requirements,
                edits=critique.suggested_edits
            )
            
        raise ValueError(f"The meal-planning model could not generate a valid plan for {day_name}")

    def _normalize_day(
        self,
        result: dict | list,
        day_name: str,
        daily_targets: dict,
        preferences: PreferenceProfile,
    ) -> dict:
        """Validate LLM JSON and retain only the public response shape."""
        if isinstance(result, list):
            if not result:
                raise ValueError("The meal-planning model returned an empty list")
            result = result[0]
        if not isinstance(result, dict):
            raise ValueError("The meal plan must be a JSON object")
        if all(key in result for key in ("b", "m", "l", "e", "d")):
            result = self._expand_compact_result(result, daily_targets, preferences)

        normalized: dict = {"day": day_name}
        for meal_key in MEAL_KEYS:
            meal = result.get(meal_key)
            if not isinstance(meal, dict):
                raise ValueError(f"The meal-planning model omitted required meal: {meal_key}")
            ingredients = [
                normalize_ingredient_for_budget(
                    str(item).strip(),
                    preferences.budget.value,
                    preferences.dietary_preference.value,
                )
                for item in meal["ingredients"]
                if str(item).strip()
            ]
            estimated_cost = estimate_meal_cost(ingredients, preferences.regional_cuisine)
            normalized[meal_key] = {
                "name": str(meal["name"]).strip(),
                "ingredients": ingredients,
                "calories": float(meal["calories"]),
                "protein_g": float(meal["protein_g"]),
                "carbs_g": float(meal["carbs_g"]),
                "fat_g": float(meal["fat_g"]),
                "fiber_g": float(meal["fiber_g"]),
                "preparation_time_minutes": int(meal["preparation_time_minutes"]),
                "difficulty": str(meal["difficulty"]).strip().lower(),
                "estimated_cost_inr": estimated_cost,
                "affordability_score": calculate_meal_affordability(ingredients, estimated_cost),
                "recipe_steps": [str(step).strip() for step in meal["recipe_steps"] if str(step).strip()],
            }
        totals = result.get("daily_totals")
        if not isinstance(totals, dict):
            raise ValueError("The meal-planning model omitted required daily_totals")
        normalized["daily_totals"] = {
            "calories": float(totals["calories"]),
            "protein_g": float(totals["protein_g"]),
            "carbs_g": float(totals["carbs_g"]),
            "fat_g": float(totals["fat_g"]),
            "fiber_g": float(totals["fiber_g"]),
            "water_ml": float(totals["water_ml"]),
        }
        normalized["grocery_recommendations"] = self._normalize_groceries(
            result.get("grocery_recommendations", [])
        )
        return normalized

    def _expand_compact_result(
        self, result: dict, daily_targets: dict, preferences: PreferenceProfile
    ) -> dict:
        """Expand compact LLM dishes and allocate target-based serving estimates."""
        meal_map = {
            "b": "breakfast",
            "m": "mid_morning_snack",
            "l": "lunch",
            "e": "evening_snack",
            "d": "dinner",
        }
        shares = {
            "breakfast": 0.25,
            "mid_morning_snack": 0.10,
            "lunch": 0.30,
            "evening_snack": 0.10,
            "dinner": 0.25,
        }
        expanded: dict = {}
        for short_key, meal_key in meal_map.items():
            meal = result.get(short_key, {})
            share = shares[meal_key]
            is_snack = "snack" in meal_key
            ingredients = [
                normalize_ingredient_for_budget(
                    str(item).strip(),
                    preferences.budget.value,
                    preferences.dietary_preference.value,
                )
                for item in meal.get("i", [])
                if str(item).strip()
            ]
            estimated_cost = estimate_meal_cost(ingredients, preferences.regional_cuisine)
            expanded[meal_key] = {
                "name": str(meal.get("n", "")).strip(),
                "ingredients": ingredients,
                "calories": round(float(daily_targets.get("calories", 0)) * share, 1),
                "protein_g": round(float(daily_targets.get("protein_g", 0)) * share, 1),
                "carbs_g": round(float(daily_targets.get("carbs_g", 0)) * share, 1),
                "fat_g": round(float(daily_targets.get("fat_g", 0)) * share, 1),
                "fiber_g": round(float(daily_targets.get("fiber_g", 0)) * share, 1),
                "preparation_time_minutes": 10 if is_snack else 25,
                "difficulty": "easy" if preferences.cooking_skill.value == "beginner" else "moderate",
                "estimated_cost_inr": estimated_cost,
                "affordability_score": calculate_meal_affordability(ingredients, estimated_cost),
                "recipe_steps": ["Prepare the listed ingredients and cook to taste."],
            }
        expanded["daily_totals"] = {
            key: float(daily_targets.get(key, 0))
            for key in ("calories", "protein_g", "carbs_g", "fat_g", "fiber_g", "water_ml")
        }
        expanded["grocery_recommendations"] = []
        return expanded

    def _normalize_groceries(self, items: list) -> list[dict[str, str]]:
        if not isinstance(items, list):
            raise ValueError("Meal-plan grocery_recommendations must be a list")
        groceries = []
        for item in items:
            if isinstance(item, dict) and item.get("ingredient") and item.get("quantity"):
                groceries.append({
                    "ingredient": str(item["ingredient"]),
                    "quantity": str(item["quantity"]),
                })
        return groceries

    def _validate_constraints(
        self, day_plan: dict, preferences: PreferenceProfile, daily_targets: dict
    ) -> None:
        """Reject meals that violate explicit user exclusions before returning them."""
        exclusions = [*preferences.allergies, *preferences.dislikes]
        preference = preferences.dietary_preference.value
        if preference in {"vegetarian", "eggetarian", "vegan"}:
            exclusions.extend(["chicken", "fish", "mutton", "lamb", "pork", "beef", "prawn", "shrimp", "meat"])
        if preference in {"vegetarian", "vegan"}:
            exclusions.append("egg")
        if preference == "vegan":
            exclusions.extend(["milk", "curd", "yogurt", "paneer", "ghee", "butter", "cheese", "cream", "dairy"])

        parts: list[str] = []
        for key in MEAL_KEYS:
            parts.extend([day_plan[key]["name"], *day_plan[key]["ingredients"]])
        searchable = " ".join(parts).lower()
        for exclusion in exclusions:
            term = exclusion.strip().lower()
            if term and re.search(rf"\b{re.escape(term)}\b", searchable):
                raise ValueError(f"meal includes excluded ingredient '{term}'")
        for meal_key in MEAL_KEYS:
            if not day_plan[meal_key]["name"] or not day_plan[meal_key]["ingredients"]:
                raise ValueError(f"{meal_key} must include an LLM-generated dish and ingredients")

        daily_cost = sum(float(day_plan[meal_key]["estimated_cost_inr"]) for meal_key in MEAL_KEYS)
        limit = budget_limit(preferences.budget.value)
        if daily_cost > limit:
            raise ValueError(
                f"daily cost INR {daily_cost:g} exceeds {preferences.budget.value} budget cap INR {limit:g}"
            )

        tolerance = 0.20
        for nutrient in ("calories", "protein_g", "carbs_g", "fat_g", "fiber_g"):
            target = float(daily_targets.get(nutrient) or 0)
            actual = float(day_plan["daily_totals"].get(nutrient) or 0)
            if target and abs(actual - target) / target > tolerance:
                raise ValueError(
                    f"{nutrient} total {actual:g} must be within 20% of target {target:g}"
                )
