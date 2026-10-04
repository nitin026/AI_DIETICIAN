"""
services/user_exclusions.py

The exclusion set for a signed-in user, from their saved profile.

Swap, substitution and recipe routes used to take the diet from the request
body (or not at all) and never saw the user's allergies, dislikes or
conditions. They now load the profile the server holds, so a client cannot
omit an allergy by leaving a field out, and every route that emits food
screens it with the same rules as the meal planner.
"""
from __future__ import annotations

from loguru import logger

from backend.models.request_models import HealthProfile, PreferenceProfile
from backend.services.food_ontology import ExclusionSet, build_exclusions
from backend.services.storage_service import storage


def saved_profiles(user_id: str) -> tuple[HealthProfile | None, PreferenceProfile | None]:
    saved = storage.get_profile(user_id) or {}
    health = prefs = None
    try:
        if isinstance(saved.get("health_profile"), dict):
            health = HealthProfile(**saved["health_profile"])
    except Exception as exc:  # noqa: BLE001 - a stale profile is "unknown"
        logger.info("Saved health profile for {} did not validate: {}", user_id, exc)
    try:
        if isinstance(saved.get("preference_profile"), dict):
            prefs = PreferenceProfile(**saved["preference_profile"])
    except Exception as exc:  # noqa: BLE001
        logger.info("Saved preference profile for {} did not validate: {}", user_id, exc)
    return health, prefs


def exclusions_for_user(user_id: str, day: str | None = None, diet_override: str | None = None) -> ExclusionSet:
    """
    Everything `user_id` must not be served. With no saved preferences the
    diet falls back to `diet_override` or vegetarian, the most restrictive of
    the common defaults, rather than to "anything goes".
    """
    from backend.agents.meal_planner import MealPlannerAgent

    health, prefs = saved_profiles(user_id)
    if prefs is None:
        return build_exclusions(diet=diet_override or "vegetarian")
    return MealPlannerAgent.exclusion_terms(prefs, health, day)
