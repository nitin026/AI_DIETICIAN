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
from backend.services.conditions import parse_conditions
from backend.services.food_composition import estimate_meal_nutrition
from backend.services.food_ontology import ExclusionSet, build_exclusions
from backend.services import my_plate
from backend.services.youtube_service import get_recipe_url
from backend.services.quality_control_service import critique_meal_plan
from backend.prompts.critic_prompts import build_meal_plan_regeneration_prompt

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MEAL_KEYS = ("breakfast", "mid_morning_snack", "lunch", "evening_snack", "dinner")

#: Share of the day's *energy* allocated to each slot. Energy is the one number
#: that is genuinely prescribed; protein, carbohydrate, fat and fibre are then
#: computed from the food that fills the slot (see services/food_composition.py)
#: rather than assumed to follow the same split.
MEAL_ENERGY_SHARES: dict[str, float] = {
    "breakfast": 0.25,
    "mid_morning_snack": 0.10,
    "lunch": 0.30,
    "evening_snack": 0.10,
    "dinner": 0.25,
}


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


class ConsentDeclined(Exception):
    """The person has refused AI processing; use the template week."""


class MealPlannerAgent:
    """Generate a fully LLM-driven week, one day at a time to prevent truncation."""

    async def generate(
        self,
        health_profile: HealthProfile,
        preference_profile: PreferenceProfile,
        daily_targets: dict,
        progress: Callable[[int, int], None] | None = None,
        allow_llm: bool = True,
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
        degraded_reasons: list[str] = []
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
                    if not allow_llm:
                        raise ConsentDeclined()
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
                    day_plan["source"] = "llm"
                except Exception as exc:
                    # BioMistral is the local provider: a failure there is a real
                    # error worth surfacing, not a rate limit to paper over.
                    if provider == "biomistral":
                        raise
                    logger.warning(
                        f"LLM day generation failed for {day_name} ({exc}); using deterministic fallback."
                    )
                    if fallback_week is None:
                        fallback_week = self._fallback_week(
                            daily_targets, preference_profile, health_profile
                        )
                    day_plan = next(d for d in fallback_week if d["day"] == day_name)
                    day_plan["source"] = "template"
                    # Recorded so the response can say *why* personalisation did
                    # not run. A template week that looks identical to a
                    # personalised one is the thing that made this invisible.
                    degraded_reasons.append(self._degradation_reason(exc))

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

        # ── Final exclusion gate ───────────────────────────────────────────
        # Runs on every day regardless of which path produced it. The audit found
        # the fallback branch returning unvalidated days; a gate here means no
        # future branch can reintroduce that class of bug, because nothing leaves
        # this method without passing it.
        self._enforce_exclusions(generated_days, preference_profile, health_profile)

        # ── Post-processing ────────────────────────────────────────────────
        # Recipe lookups for all 35 meals go out in one gather instead of seven
        # sequential five-item gathers.
        lookup_targets = [
            (day_index, meal_key, generated_days[day_index][meal_key]["name"])
            for day_index in range(len(generated_days))
            for meal_key in MEAL_KEYS
            if not generated_days[day_index][meal_key].get("unavailable")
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

        # Recompute totals: an emptied slot must not still be credited to the day.
        for day_plan in generated_days:
            day_plan["daily_totals"] = self._sum_day(day_plan, daily_targets)
            day_plan["food_groups"] = my_plate.day_coverage(
                {key: day_plan[key] for key in MEAL_KEYS},
                float(daily_targets.get("calories") or 2000),
            )
            day_plan["fasting"] = preference_profile.fasting_on(day_plan.get("day"))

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

        template_days = [day["day"] for day in week if day.get("source") == "template"]
        return MealPlanResponse(
            week=week,
            weekly_grocery_list=groceries,
            macro_gap_vs_target=self._macro_gap(week, daily_targets),
            # Without this a fully templated week is indistinguishable from a
            # personalised one. Users of a health tool are entitled to know when
            # the personalisation did not run.
            degraded=bool(template_days),
            degraded_days=template_days,
            degraded_reason=(
                f"{len(template_days)} of {len(week)} days came from a standard template "
                f"because the AI planner was unavailable ({'; '.join(dict.fromkeys(degraded_reasons))})."
                if template_days else None
            ),
            exclusion_notes=self.exclusion_terms(preference_profile, health_profile).notes,
        )

    @staticmethod
    def _macro_gap(week: list[dict], daily_targets: dict) -> dict:
        """
        How the week's food compares with the prescription, per nutrient.

        Now that macros are computed from the food rather than copied from the
        targets, the two can disagree — and usually do: an Indian vegetarian
        week portioned to its energy allocation runs carbohydrate-heavy against
        a diabetic's target. That gap is clinically meaningful, so it is
        reported rather than asserted away. `_validate_constraints` deliberately
        does not reject on it; see the comment there.
        """
        gap: dict[str, dict] = {}
        for nutrient in ("calories", "protein_g", "carbs_g", "fat_g", "fiber_g"):
            values = [day["daily_totals"].get(nutrient) for day in week]
            known = [float(v) for v in values if v is not None]
            target = float(daily_targets.get(nutrient) or 0)
            if not known or not target:
                continue
            average = sum(known) / len(known)
            gap[nutrient] = {
                "target": round(target, 1),
                "plan_average": round(average, 1),
                "difference": round(average - target, 1),
                "percent_of_target": round(average / target * 100, 1),
                "days_measured": len(known),
            }
        return gap

    @staticmethod
    def _degradation_reason(exc: BaseException) -> str:
        """A short, user-facing reason a day fell back to the template."""
        import httpx

        if isinstance(exc, httpx.HTTPStatusError):
            status = exc.response.status_code
            if status == 429:
                return "the AI provider's rate limit was reached"
            if status == 404:
                return "the configured AI model is unavailable"
            if status in (401, 403):
                return "the AI provider rejected our credentials"
            return f"the AI provider returned HTTP {status}"
        if isinstance(exc, ConsentDeclined):
            return "AI processing is switched off in your privacy settings"
        if isinstance(exc, httpx.TimeoutException):
            return "the AI provider timed out"
        if isinstance(exc, httpx.NetworkError):
            return "the AI provider could not be reached"
        return "the AI planner returned an unusable response"

    def _enforce_exclusions(
        self,
        days: list[dict],
        preferences: PreferenceProfile,
        health_profile: HealthProfile | None = None,
    ) -> None:
        """
        Replace any meal containing an excluded term with an empty slot.

        Mutates in place. This is deliberately a *replacement* and not an
        exception: failing the whole request would tempt a caller to retry into
        the same unvalidated fallback, whereas an empty slot is both safe and
        visible to the user.
        """
        for day_plan in days:
            terms = self.exclusion_terms(preferences, health_profile, day_plan.get("day"))
            for meal_key in MEAL_KEYS:
                meal = day_plan.get(meal_key)
                if not isinstance(meal, dict) or meal.get("unavailable"):
                    continue
                violation = self.first_violation(
                    meal.get("name", ""), meal.get("ingredients", []), terms
                )
                if violation:
                    logger.error(
                        "Exclusion gate removed {} on {}: dish '{}' contains '{}'. "
                        "This should have been caught upstream.",
                        meal_key, day_plan.get("day"), meal.get("name"), violation,
                    )
                    day_plan[meal_key] = self._unavailable_meal(
                        f"Removed because it contains '{violation}', which you asked to avoid."
                    )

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

    def _fallback_week(
        self,
        daily_targets: dict,
        preferences: PreferenceProfile,
        health_profile: HealthProfile | None = None,
    ) -> list[dict]:
        """
        Build a template week when the hosted LLM is rate-limited or unavailable.

        SAFETY
        ------
        This used to hand back a fixed menu that never passed through
        `_validate_constraints` — that gate ran only on LLM output. Because this
        branch executes precisely when the LLM is down, the safety check was
        absent exactly when it was needed. A peanut-allergic user was served
        "Poha with peanuts", HTTP 200, no warning.

        The menu is now a *pool*. Each slot takes the first candidate that
        contains none of the user's excluded terms, and a slot with no safe
        candidate is emitted as explicitly unavailable rather than filled.
        """
        preference = preferences.dietary_preference.value
        vegetarian = preference in {"vegetarian", "vegan"}
        eggetarian = preference == "eggetarian"
        regional = preferences.regional_cuisine.lower()
        south = any(token in regional for token in ("south", "tamil", "kerala", "andhra", "karnataka"))

        if south:
            breakfasts = [
                ("Vegetable oats upma", ["oats", "onion", "carrot", "mustard seeds", "oil"]),
                ("Idli with sambar", ["idli rice", "urad dal", "toor dal", "mixed vegetables", "oil"]),
                ("Ragi porridge with almonds", ["ragi flour", "almond", "jaggery", "milk"]),
                ("Vegetable semiya upma", ["semiya", "beans", "carrot", "oil"]),
                ("Pesarattu with chutney", ["green gram", "rice", "ginger", "coriander", "oil"]),
                ("Millet pongal", ["millet", "moong dal", "pepper", "cumin", "oil"]),
                ("Adai with vegetable chutney", ["chana dal", "toor dal", "rice", "coriander", "oil"]),
            ]
            lunches = [
                ("Sambar rice with cucumber salad", ["rice", "toor dal", "mixed vegetables", "cucumber", "oil"]),
                ("Lemon millet rice with dal", ["millet", "moong dal", "lemon", "oil"]),
                ("Brown rice rasam with cabbage poriyal", ["brown rice", "toor dal", "tomato", "cabbage"]),
                ("Rice, dal, and mixed vegetable kootu", ["rice", "moong dal", "mixed vegetables", "coconut", "oil"]),
                ("Vegetable bisi bele bath", ["rice", "toor dal", "mixed vegetables", "oil"]),
                ("Tamarind rice with dal and salad", ["rice", "tamarind", "toor dal", "salad"]),
            ]
            dinners = [
                ("Ragi dosa with chutney", ["ragi flour", "rice", "coriander", "oil"]),
                ("Vegetable pongal", ["rice", "moong dal", "pepper", "mixed vegetables", "ghee"]),
                ("Vegetable uttapam", ["rice", "urad dal", "onion", "tomato", "oil"]),
                ("Tomato rice with sprouts salad", ["rice", "tomato", "sprouts", "oil"]),
                ("Millet upma with dal", ["millet", "moong dal", "mixed vegetables", "oil"]),
                ("Vegetable stew with appam", ["rice", "coconut", "mixed vegetables", "oil"]),
            ]
        else:
            breakfasts = [
                ("Vegetable dalia", ["broken wheat", "mixed vegetables", "oil", "cumin"]),
                ("Besan chilla with mint chutney", ["besan", "onion", "tomato", "coriander", "oil"]),
                ("Oats porridge with almonds", ["oats", "almond", "cinnamon", "milk"]),
                ("Sprouts chaat with toast", ["sprouts", "onion", "tomato", "lemon", "multigrain bread", "peanut"]),
                ("Moong dal cheela", ["moong dal", "ginger", "coriander", "oil"]),
                ("Vegetable poha", ["poha", "onion", "peas", "curry leaves", "oil"]),
                ("Stuffed vegetable paratha", ["atta", "mixed vegetables", "oil"]),
                ("Ragi porridge with jaggery", ["ragi flour", "jaggery", "milk"]),
            ]
            lunches = [
                ("Rajma brown rice with salad", ["rajma", "brown rice", "onion", "tomato", "salad", "oil"]),
                ("Chole with millet roti", ["chickpea", "millet", "onion", "tomato", "oil"]),
                ("Dal, rice, and lauki sabzi", ["toor dal", "rice", "lauki", "oil"]),
                ("Soya matar curry with roti", ["soy chunks", "peas", "atta", "tomato", "oil"]),
                ("Sambar millet bowl", ["millet", "toor dal", "mixed vegetables", "oil"]),
                ("Chana masala with jeera rice", ["chickpea", "rice", "cumin", "tomato", "oil"]),
                ("Masoor dal with rice and salad", ["masoor dal", "rice", "salad", "oil"]),
            ]
            dinners = [
                ("Phulka with mixed veg and dal", ["atta", "mixed vegetables", "toor dal", "oil"]),
                ("Moong dal khichdi with salad", ["moong dal", "rice", "salad", "cumin", "ghee"]),
                ("Vegetable pulao", ["rice", "mixed vegetables", "oil", "spices"]),
                ("Dal tadka with tinda sabzi", ["toor dal", "tinda", "oil", "cumin"]),
                ("Chana dal with rice", ["chana dal", "rice", "onion", "oil"]),
                ("Palak dal with phulka", ["spinach", "moong dal", "atta", "oil"]),
                ("Mixed vegetable curry with roti", ["mixed vegetables", "atta", "tomato", "oil"]),
            ]

        # Dairy-bearing options are appended, not inlined, so the vegan screen
        # simply never selects them rather than emptying whole slots.
        if preference != "vegan":
            breakfasts += [
                ("Besan chilla with curd", ["besan", "curd", "onion", "coriander"]),
                ("Multigrain toast with curd and fruit", ["multigrain bread", "curd", "seasonal fruit"]),
            ]
            lunches += [
                ("Kadhi with rice and kachumber", ["besan", "curd", "rice", "cucumber", "onion"]),
                ("Vegetable khichdi with curd", ["rice", "moong dal", "curd", "mixed vegetables", "ghee"]),
            ]
            dinners += [
                ("Paneer bhurji with phulka", ["paneer", "onion", "tomato", "atta"]),
                ("Vegetable pulao with raita", ["rice", "mixed vegetables", "curd", "cucumber"]),
            ]

        if not vegetarian and not eggetarian:
            breakfasts = [("Egg bhurji with roti", ["egg", "onion", "tomato", "atta"]), *breakfasts]
            lunches = [
                ("Chicken curry with rice and salad", ["chicken", "rice", "onion", "tomato", "salad"]),
                ("Fish curry with rice and salad", ["fish", "rice", "tomato", "salad"]),
                *lunches,
            ]
        elif eggetarian:
            breakfasts = [("Egg bhurji with roti", ["egg", "onion", "tomato", "atta"]), *breakfasts]

        snacks_morning = [
            ("Seasonal fruit bowl", ["seasonal fruit"]),
            ("Roasted chana with lemon", ["roasted chana", "lemon"]),
            ("Roasted makhana", ["makhana", "oil"]),
            ("Guava with chaat masala", ["guava", "chaat masala"]),
            ("Boiled corn with lemon", ["corn", "lemon"]),
        ]
        snacks_evening = [
            ("Cucumber and carrot sticks", ["cucumber", "carrot", "lemon"]),
            ("Steamed corn salad", ["corn", "onion", "tomato", "lemon"]),
            ("Vegetable soup", ["mixed vegetables", "pepper"]),
            ("Roasted peanuts with lemon", ["peanut", "lemon"]),
        ]
        if preference != "vegan":
            snacks_morning.append(("Fruit with curd", ["seasonal fruit", "curd"]))
            snacks_evening.append(("Buttermilk with sprouts chaat", ["buttermilk", "sprouts", "lemon"]))

        pools = {
            "breakfast": breakfasts,
            "mid_morning_snack": snacks_morning,
            "lunch": lunches,
            "evening_snack": snacks_evening,
            "dinner": dinners,
        }
        # Vrat days put the fasting staples first; every other dish fails the
        # fasting screen on those days, so without these the slots would empty.
        vrat_pools = {
            "breakfast": [
                ("Sabudana khichdi", ["sabudana", "peanut", "potato", "ghee", "sendha namak", "cumin"]),
                ("Rajgira porridge with fruit", ["rajgira", "milk", "seasonal fruit"]),
                ("Makhana and fruit bowl", ["makhana", "seasonal fruit", "curd"]),
            ],
            "mid_morning_snack": [("Seasonal fruit bowl", ["seasonal fruit"]),
                                  ("Roasted makhana", ["makhana", "ghee", "sendha namak"])],
            "lunch": [
                ("Kuttu ki roti with aloo sabzi", ["kuttu", "potato", "curd", "ghee", "sendha namak", "cumin"]),
                ("Samak rice with lauki curry", ["samak rice", "lauki", "curd", "ghee", "sendha namak"]),
                ("Singhara roti with arbi sabzi", ["singhara atta", "arbi", "ghee", "sendha namak"]),
            ],
            "evening_snack": [("Fruit with curd", ["seasonal fruit", "curd"]),
                              ("Roasted peanuts", ["peanut", "sendha namak"])],
            "dinner": [
                ("Rajgira paratha with curd", ["rajgira", "potato", "curd", "ghee", "sendha namak"]),
                ("Sweet potato chaat with curd", ["sweet potato", "curd", "lemon", "sendha namak"]),
                ("Samak rice khichdi", ["samak rice", "peanut", "potato", "ghee", "sendha namak"]),
            ],
        }

        used: set[str] = set()
        week: list[dict] = []
        for day_name in DAYS:
            terms = self.exclusion_terms(preferences, health_profile, day_name)
            fasting = preferences.fasting_on(day_name) in ("navratri", "ekadashi", "weekly_vrat")
            chosen: dict[str, tuple[str, list[str]] | None] = {
                meal_key: self._pick_safe_dish(
                    (vrat_pools[meal_key] + pool) if fasting else pool, terms, used
                )
                for meal_key, pool in pools.items()
            }
            week.append(self._fallback_day(day_name, chosen, daily_targets, preferences, terms))
        return week

    @staticmethod
    def _pick_safe_dish(
        pool: list[tuple[str, list[str]]], terms, used: set[str]
    ) -> tuple[str, list[str]] | None:
        """
        First dish in `pool` that is safe for this user and not already used.

        Falls back to repeating a safe dish before it gives up, because a repeated
        safe meal is a far better outcome than an excluded one. Returns None only
        when every candidate in the pool is excluded.
        """
        safe = [
            (name, ingredients) for name, ingredients in pool
            if MealPlannerAgent.first_violation(name, ingredients, terms) is None
        ]
        if not safe:
            return None
        for candidate in safe:
            if candidate[0].lower() not in used:
                used.add(candidate[0].lower())
                return candidate
        return safe[0]          # pool exhausted: repeat rather than serve an exclusion

    def _fallback_day(
        self,
        day_name: str,
        meals: dict[str, tuple[str, list[str]] | None],
        daily_targets: dict,
        preferences: PreferenceProfile,
        terms: ExclusionSet | None = None,
    ) -> dict:
        # Energy is the only target this needs: the macros now follow from the
        # food (see _nutrition_fields), so the protein / carb / fat / fibre
        # locals that used to be split by `share` have no reader left.
        calories = float(daily_targets.get("calories") or 1800)
        shares = MEAL_ENERGY_SHARES
        if terms is None:
            terms = self.exclusion_terms(preferences, day=day_name)
        day: dict = {"day": day_name}
        for meal_key, share in shares.items():
            chosen = meals.get(meal_key)
            if chosen is None:
                # Every candidate for this slot was excluded for this user. An
                # empty slot is safe; a guessed one is not.
                day[meal_key] = self._unavailable_meal(
                    "No template dish for this slot is free of your listed allergies "
                    "and dislikes. Try again once the AI planner is reachable."
                )
                continue

            name, ingredients = chosen
            name, normalized_ingredients, substitutions = self._apply_budget(
                name, ingredients, preferences, terms
            )
            # Budget substitution can introduce an ingredient the dish name never
            # mentioned, so re-screen after normalising rather than before.
            violation = self.first_violation(name, normalized_ingredients, terms)
            if violation:
                day[meal_key] = self._unavailable_meal(
                    f"The template dish for this slot contains '{violation}', which you asked to avoid."
                )
                continue

            estimated_cost = estimate_meal_cost(normalized_ingredients, preferences.regional_cuisine)
            day[meal_key] = {
                "name": name,
                "ingredients": normalized_ingredients,
                **self._nutrition_fields(normalized_ingredients, calories * share),
                "preparation_time_minutes": 15 if "snack" in meal_key else 25,
                "difficulty": "easy" if preferences.cooking_skill.value == "beginner" else "moderate",
                "estimated_cost_inr": estimated_cost,
                "affordability_score": calculate_meal_affordability(normalized_ingredients, estimated_cost),
                "substitutions": substitutions,
                # Generic cooking advice is not a recipe for this dish. An
                # empty list means "not generated"; the UI offers to fetch
                # steps for one dish on demand (POST /meal-plan/recipe).
                "recipe_steps": [],
            }
        day["daily_totals"] = self._sum_day(day, daily_targets)
        day["grocery_recommendations"] = []
        return day

    @staticmethod
    def _apply_budget(
        name: str, ingredients: list[str], preferences: PreferenceProfile, exclusions=None
    ) -> tuple[str, list[str], list[dict]]:
        """
        Substitute what the budget cannot carry, and keep the name truthful.

        Budget substitution swapped ingredients but never touched the dish
        name, so a plan offered "Paneer Paratha" made of soy chunks and "Oats
        porridge with almonds" made of peanuts. For a reader with a peanut
        allergy that is not a cosmetic problem, and for everyone else it is a
        recipe that cannot be followed.

        The name is rewritten where it names a swapped ingredient, and every
        swap is recorded so the UI can say what changed and why rather than
        presenting the substitute as the original plan.
        """
        budget = preferences.budget.value
        diet = preferences.dietary_preference.value

        substituted: list[str] = []
        substitutions: list[dict] = []
        for item in ingredients:
            # The substitute is screened against this user's exclusions: the
            # cheapest nut used to be peanut, whatever the user's allergies.
            replacement = normalize_ingredient_for_budget(item, budget, diet, exclusions)
            substituted.append(replacement)
            if replacement.strip().lower() != item.strip().lower():
                substitutions.append({
                    "original": item,
                    "substitute": replacement,
                    "reason": f"{item} is above the {budget} budget tier",
                })

        for swap in substitutions:
            name = MealPlannerAgent._rename_for_substitute(
                name, swap["original"], swap["substitute"]
            )
        return name, substituted, substitutions

    @staticmethod
    def _rename_for_substitute(name: str, original: str, substitute: str) -> str:
        """
        Replace an ingredient's name inside a dish name, if it appears there.

        Whole words only: "Dal" must not match inside "Dalia". A name that
        does not mention the swapped ingredient is left exactly as it was --
        renaming on a guess would be its own kind of wrong.

        Singular and plural both count. Ingredient lists and dish names
        disagree about this constantly — the template that broke this first
        listed "almond" and was called "Oats porridge with almonds" — and an
        exact-word match left the name still advertising an ingredient that
        had been swapped out, which is the whole defect this exists to fix.
        """
        stem = original.strip()
        if len(stem) > 3 and stem.lower().endswith("s"):
            stem = stem[:-1]
        pattern = re.compile(rf"\b{re.escape(stem)}(?:es|s)?\b", re.IGNORECASE)
        if not pattern.search(name):
            return name

        def _match_case(match: re.Match) -> str:
            found = match.group(0)
            if found.isupper():
                return substitute.upper()
            if found[:1].isupper():
                return substitute[:1].upper() + substitute[1:]
            return substitute

        return pattern.sub(_match_case, name)

    @staticmethod
    def _nutrition_fields(ingredients: list[str], target_kcal: float) -> dict:
        """
        Macros for one meal, computed from its ingredients.

        Replaces `daily_target x fixed_share`, which reported the same numbers
        for every dish in a slot regardless of what was in it. Calories stay
        anchored to the slot's allocation because that is prescribed; the rest
        now follows from the food.

        When too few ingredients resolve against the composition table the
        macros come back as None and the meal is labelled "unavailable"
        confidence, so the UI can say "not calculated" instead of showing a
        number nobody computed.
        """
        nutrition = estimate_meal_nutrition(ingredients, target_kcal)
        return {
            "calories": nutrition.calories,
            "protein_g": nutrition.protein_g,
            "carbs_g": nutrition.carbs_g,
            "fat_g": nutrition.fat_g,
            "fiber_g": nutrition.fiber_g,
            "portions_g": nutrition.portions,
            "household_measures": nutrition.household,
            "nutrition_confidence": nutrition.confidence,
            "unresolved_ingredients": nutrition.unresolved,
        }

    @staticmethod
    def _unavailable_meal(reason: str) -> dict:
        """
        An explicitly empty meal slot.

        Rendered by the frontend as "no safe option", never as food. Zeroed
        macros keep the day's totals honest instead of crediting the user with
        calories they were never given a meal for.
        """
        return {
            "name": "No safe option available",
            "ingredients": [],
            "calories": 0.0,
            "protein_g": 0.0,
            "carbs_g": 0.0,
            "fat_g": 0.0,
            "fiber_g": 0.0,
            "preparation_time_minutes": 0,
            "difficulty": "easy",
            "estimated_cost_inr": 0.0,
            "affordability_score": 0.0,
            "recipe_steps": [],
            "substitutions": [],
            "portions_g": {},
            "nutrition_confidence": "unavailable",
            "unresolved_ingredients": [],
            "unavailable": True,
            "unavailable_reason": reason,
        }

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
        exclusions = self.exclusion_terms(preference_profile, health_profile, day_name)
        # Data minimisation: the planner needs the clinical facts, not who the
        # person is. Name and occupation are not sent to the model provider.
        health_for_llm = health_profile.model_dump(mode="json", exclude={"name", "occupation"})
        prompt = build_single_day_prompt(
            day_name=day_name,
            day_number=day_number,
            daily_targets=daily_targets,
            health_profile=health_for_llm,
            medication_warnings=medication_warnings(health_profile.medications),
            preference_profile=preference_profile.model_dump(mode="json"),
            price_context=food_price_context(
                preference_profile.budget.value, preference_profile.regional_cuisine
            ),
            used_meals=used_meals,
            icmr_context=icmr_context,
            avoid=sorted({rule[2] for rule in exclusions.rules}),
            fasting=preference_profile.fasting_on(day_name),
        )
        best_normalized = None
        best_score = -1.0
        # Every retry is built from the original prompt plus the latest
        # feedback only. Appending to `prompt` nested each critique inside the
        # next, so the third attempt carried two stale critiques.
        base_prompt = prompt
        critic_constraints = {
            "diet": preference_profile.dietary_preference.value,
            "fasting": preference_profile.fasting_on(day_name),
            "never_serve": sorted({rule[2] for rule in exclusions.rules}),
            "conditions": list(health_profile.diseases),
            "pregnant": bool(health_profile.pregnant),
            "age": health_profile.age,
        }

        for attempt in range(3):
            result = await llm_service.generate_json(
                prompt, system=MEAL_SYSTEM, task="meal_plan"
            )

            try:
                normalized = self._normalize_day(result, day_name, daily_targets, preference_profile)
                self._validate_constraints(normalized, preference_profile, daily_targets, exclusions)
            except ValueError as exc:
                if attempt == 2:
                    if best_normalized:
                        return best_normalized
                    raise
                prompt = (base_prompt + f"\nYour previous JSON violated this constraint: {exc}. "
                          "Regenerate the day correctly.")
                continue

            # A critic failure must not take the whole day down to the template
            # (it used to raise TypeError on None totals, outside any try).
            try:
                critique = await critique_meal_plan(
                    normalized, daily_targets, used_ingredients, critic_constraints
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Critic failed for {day_name} ({exc}); keeping the validated day.")
                return best_normalized or normalized
            if critique.score > best_score:
                best_score = critique.score
                best_normalized = normalized

            if critique.score >= 8.0:
                return normalized

            if attempt == 2:
                return best_normalized

            prompt = build_meal_plan_regeneration_prompt(
                original_prompt=base_prompt,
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
            if not isinstance(meal.get("ingredients"), list) or not meal.get("name"):
                raise ValueError(f"{meal_key} must name a dish and list its ingredients")
            name, ingredients, substitutions = self._apply_budget(
                str(meal["name"]).strip(),
                [str(item).strip() for item in meal["ingredients"] if str(item).strip()],
                preferences,
            )
            estimated_cost = estimate_meal_cost(ingredients, preferences.regional_cuisine)
            normalized[meal_key] = {
                "name": name,
                "ingredients": ingredients,
                "substitutions": substitutions,
                # Macros are computed from the ingredients, not read from the
                # model. The same rule the nutrient engine already enforces:
                # the LLM may name the food, it may not state the numbers.
                **self._nutrition_fields(
                    ingredients,
                    float(daily_targets.get("calories", 0)) * MEAL_ENERGY_SHARES[meal_key],
                ),
                "preparation_time_minutes": int(meal.get("preparation_time_minutes") or (10 if "snack" in meal_key else 25)),
                "difficulty": str(meal.get("difficulty") or "moderate").strip().lower(),
                "estimated_cost_inr": estimated_cost,
                "affordability_score": calculate_meal_affordability(ingredients, estimated_cost),
                "recipe_steps": [
                    str(step).strip() for step in (meal.get("recipe_steps") or []) if str(step).strip()
                ],
            }
        # Totals are summed from the meals rather than taken from the model, for
        # the same reason. Previously they were the model's own claim, or in the
        # compact path a copy of the targets, which made the "within 20% of
        # target" check compare the targets against themselves.
        normalized["daily_totals"] = self._sum_day(normalized, daily_targets)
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
        expanded: dict = {}
        for short_key, meal_key in meal_map.items():
            meal = result.get(short_key, {})
            share = MEAL_ENERGY_SHARES[meal_key]
            is_snack = "snack" in meal_key
            name, ingredients, substitutions = self._apply_budget(
                str(meal.get("n", "")).strip(),
                [str(item).strip() for item in meal.get("i", []) if str(item).strip()],
                preferences,
            )
            estimated_cost = estimate_meal_cost(ingredients, preferences.regional_cuisine)
            expanded[meal_key] = {
                "name": name,
                "ingredients": ingredients,
                "substitutions": substitutions,
                **self._nutrition_fields(
                    ingredients, float(daily_targets.get("calories", 0)) * share
                ),
                "preparation_time_minutes": 10 if is_snack else 25,
                "difficulty": "easy" if preferences.cooking_skill.value == "beginner" else "moderate",
                "estimated_cost_inr": estimated_cost,
                "affordability_score": calculate_meal_affordability(ingredients, estimated_cost),
                # The compact prompt does not ask for steps -- they cost more
                # tokens than the whole rest of the day (see the rate-limit
                # arithmetic in llm_service). "Prepare the listed ingredients
                # and cook to taste" is not a recipe; an empty list is honest,
                # and POST /meal-plan/recipe generates real steps for one dish
                # when the reader opens it.
                "recipe_steps": [],
            }
        expanded["daily_totals"] = self._sum_day(expanded, daily_targets)
        expanded["grocery_recommendations"] = []
        return expanded

    @staticmethod
    def _sum_day(day_plan: dict, daily_targets: dict) -> dict:
        """
        Add up what the day's meals actually contain.

        This used to be a copy of the targets, which made the "within 20% of
        target" check in _validate_constraints compare the targets against
        themselves and therefore always pass.
        """
        totals: dict[str, float | None] = {}
        for nutrient in ("calories", "protein_g", "carbs_g", "fat_g", "fiber_g"):
            values = [
                day_plan[key].get(nutrient)
                for key in MEAL_KEYS
                if isinstance(day_plan.get(key), dict)
            ]
            known = [float(v) for v in values if v is not None]
            # A day with an uncomputable meal gets no total for that nutrient,
            # rather than a total that quietly omits part of the food.
            totals[nutrient] = round(sum(known), 1) if len(known) == len(values) else None
        totals["water_ml"] = float(daily_targets.get("water_ml", 0) or 0)
        return totals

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

    @staticmethod
    def exclusion_terms(
        preferences: PreferenceProfile,
        health_profile: HealthProfile | None = None,
        day: str | None = None,
    ) -> ExclusionSet:
        """
        Everything this user must never be served on `day`.

        One ExclusionSet (services/food_ontology.py) for every path that emits
        food -- LLM days, template days, budget substitutes, swaps, recipes --
        so no path can drift. It expands allergies and dislikes into their
        synonyms, Hindi and regional names and food groups ("gluten" -> atta,
        maida, suji...), adds the diet's exclusions (Jain, sattvic, halal...),
        the fasting rules when `day` is a fasting day, and condition rules from
        the health profile (no added sugar in diabetes, no pickle or papad in
        hypertension, no gluten in coeliac disease).
        """
        conditions = None
        if health_profile is not None:
            labs = getattr(health_profile, "labs", None)
            conditions = parse_conditions(
                health_profile.diseases, egfr=getattr(labs, "egfr", None) if labs else None
            )
        fasting = preferences.fasting_on(day) if day is not None else None
        return build_exclusions(
            allergies=preferences.allergies,
            dislikes=preferences.dislikes,
            diet=preferences.dietary_preference.value,
            fasting=fasting,
            conditions=conditions,
        )

    @staticmethod
    def first_violation(name: str, ingredients: list[str], terms) -> str | None:
        """
        Return the excluded phrase found in a dish, or None if it is safe.

        `terms` is an ExclusionSet; a plain list of words is accepted for old
        callers and treated as dislikes.
        """
        if not isinstance(terms, ExclusionSet):
            terms = build_exclusions(dislikes=list(terms or []), diet="non_vegetarian")
        violation = terms.first_violation(name, ingredients)
        return violation.term if violation else None

    def _validate_constraints(
        self,
        day_plan: dict,
        preferences: PreferenceProfile,
        daily_targets: dict,
        terms: ExclusionSet | None = None,
    ) -> None:
        """Reject meals that violate explicit user exclusions before returning them."""
        if terms is None:
            terms = self.exclusion_terms(preferences, day=day_plan.get("day"))
        for key in MEAL_KEYS:
            violation = self.first_violation(
                day_plan[key]["name"], day_plan[key]["ingredients"], terms
            )
            if violation:
                raise ValueError(f"meal includes excluded ingredient '{violation}'")
        for meal_key in MEAL_KEYS:
            if not day_plan[meal_key]["name"] or not day_plan[meal_key]["ingredients"]:
                raise ValueError(f"{meal_key} must include an LLM-generated dish and ingredients")

        daily_cost = sum(float(day_plan[meal_key]["estimated_cost_inr"]) for meal_key in MEAL_KEYS)
        limit = budget_limit(preferences.budget.value)
        if daily_cost > limit:
            raise ValueError(
                f"daily cost INR {daily_cost:g} exceeds {preferences.budget.value} budget cap INR {limit:g}"
            )

        # Energy only. Macros used to be `target x fixed_share`, so this loop
        # compared the targets against themselves and could never fail. Now that
        # they are computed from the food, protein and carbohydrate legitimately
        # vary with the dish — a dal-and-rice day really is carbohydrate-heavy —
        # and rejecting the plan for that would send the model into a
        # regeneration loop chasing a split no real Indian meal has. The gap is
        # reported instead, by `macro_gap_vs_target` on the response.
        tolerance = 0.20
        actual = day_plan["daily_totals"].get("calories")
        target = float(daily_targets.get("calories") or 0)
        if target and actual is not None and abs(float(actual) - target) / target > tolerance:
            raise ValueError(
                f"calories total {float(actual):g} must be within 20% of target {target:g}"
            )
