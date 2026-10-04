"""routers/meal_plan_router.py"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger

from backend.agents.meal_planner import MealPlannerAgent
from backend.deps import assert_can_access, current_user_id
from backend.services.rate_limit import limit
from backend.models.request_models import MealPlanRequest
from backend.models.response_models import MealPlanResponse
from backend.services import job_service
from backend.services.nutrition_service import compute_baseline_nutrients
from backend.services.safety_gate import assess_fasting
from backend.services.recipe_service import generate_recipe_steps

router = APIRouter(dependencies=[Depends(current_user_id)])
planner = MealPlannerAgent()


def _resolve_targets(request: MealPlanRequest) -> dict:
    """
    Targets are always computed here, from the profile, never taken from the
    request. A client-supplied `daily_targets` used to be accepted as-is, so a
    600 kcal plan went straight past the energy floor and the nutrient
    ceilings. If the safety gate says no automated plan should be made (an
    eating disorder, weight loss under 18, diabetes in pregnancy, an emergency
    lab value), the request is refused with the gate's explanation.
    """
    baseline = compute_baseline_nutrients(request.health_profile, request.preference_profile)
    safety = baseline["safety"]
    fasting = getattr(request.preference_profile.fasting_mode, "value", None)
    fasting_gate = assess_fasting(request.health_profile, fasting)
    if fasting_gate.findings:
        merged = dict(safety)
        merged["findings"] = safety["findings"] + [f.as_dict() for f in fasting_gate.findings]
        if {"refer": 2, "emergency": 3}.get(fasting_gate.action, 0) > {"refer": 2, "emergency": 3}.get(safety["action"], 0):
            merged["action"] = fasting_gate.action
        safety = merged
    if safety["action"] in ("refer", "emergency"):
        findings = [f for f in safety["findings"] if f["action"] in ("refer", "emergency")]
        raise HTTPException(
            status_code=409,
            detail={
                "code": "safety_referral",
                "message": findings[0]["message"] if findings else "A clinician should review this first.",
                "safety": safety,
            },
        )
    targets = baseline["daily_targets"]
    supplied = request.daily_targets or {}
    if supplied and abs(float(supplied.get("calories") or 0) - targets["calories"]) > 50:
        logger.info(
            "Ignored client-supplied daily_targets (calories {} vs computed {})",
            supplied.get("calories"), targets["calories"],
        )
    return targets


@router.post("", response_model=MealPlanResponse)
async def generate_meal_plan(
    request: MealPlanRequest,
    user_id: str = limit("meal_plan"),
) -> MealPlanResponse:
    """
    Generate a 7-day personalised Indian meal plan (blocking).

    Days are generated concurrently (see MEAL_PLAN_CONCURRENCY), so this is now
    typically well under a minute. For slow providers or flaky networks prefer
    POST /generate-meal-plan/async, which returns immediately with a job id.
    """
    from backend.services import consent_service

    targets = _resolve_targets(request)
    return await planner.generate(
        health_profile=request.health_profile,
        preference_profile=request.preference_profile,
        daily_targets=targets,
        allow_llm=consent_service.has(user_id, "ai_processing"),
    )


@router.post("/async", status_code=202)
async def generate_meal_plan_async(
    request: MealPlanRequest,
    user_id: str = limit("meal_plan"),
) -> dict:
    """
    Kick off generation in the background and return a job id immediately.

    Poll GET /generate-meal-plan/jobs/{job_id} until status is
    "completed" (result attached) or "failed" (error attached).
    """

    # Resolved before the job starts, so a safety refusal reaches the client
    # as a 409 with its explanation rather than as an anonymous failed job.
    targets = _resolve_targets(request)

    async def work(job) -> dict:
        job.touch(progress={"stage": "generating", "day": 0, "of": 7, "percent": 5})

        def on_progress(done: int, total: int) -> None:
            job.touch(progress={
                "stage": "generating",
                "day": done,
                "of": total,
                "percent": 5 + int(85 * done / total),
            })

        from backend.services import consent_service

        plan = await planner.generate(
            health_profile=request.health_profile,
            preference_profile=request.preference_profile,
            daily_targets=targets,
            progress=on_progress,
            allow_llm=consent_service.has(user_id, "ai_processing"),
        )
        job.touch(progress={"stage": "finalising", "percent": 95})
        return plan.model_dump()

    job = job_service.submit("meal_plan", user_id, work)
    return {
        "job_id": job.id,
        "status": job.status,
        "poll_url": f"/generate-meal-plan/jobs/{job.id}",
    }


@router.get("/jobs/{job_id}")
async def get_meal_plan_job(
    job_id: str,
    user_id: str = Depends(current_user_id),
) -> dict:
    """Poll a background meal-plan job. Returns the plan once status=completed."""
    job = job_service.get(job_id, user_id=user_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Unknown or expired job id.")
    return job.public()


@router.delete("/jobs/{job_id}", status_code=200)
async def cancel_meal_plan_job(
    job_id: str,
    user_id: str = Depends(current_user_id),
) -> dict:
    """Cancel a running job (e.g. the user navigated away)."""
    cancelled = job_service.cancel(job_id, user_id=user_id)
    if not cancelled:
        raise HTTPException(status_code=409, detail="Job is not running or does not exist.")
    return {"job_id": job_id, "status": "cancelled"}


from pydantic import AliasChoices, BaseModel, Field
from typing import Optional
from backend.services.metabolic_service import find_meal_swaps
from backend.services.storage_service import storage
from backend.services.user_exclusions import exclusions_for_user, saved_profiles


class SwapMealRequest(BaseModel):
    """
    The frontend sent `day`, `slot`, `current_dish` and `diet_type`; this model
    expected other names, so every swap silently became "vegetarian lunch,
    450 kcal". Both spellings are accepted now. Allergies and conditions are
    not taken from the request at all -- they come from the saved profile.
    """

    user_id: Optional[str] = None
    day_name: str = Field(default="Monday", validation_alias=AliasChoices("day_name", "day"))
    meal_slot: str = Field(default="lunch", validation_alias=AliasChoices("meal_slot", "slot"))
    current_dish_name: str = Field(default="", validation_alias=AliasChoices("current_dish_name", "current_dish"))
    target_calories: float = Field(default=450.0, ge=50)
    dietary_preference: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("dietary_preference", "diet_type")
    )
    regional_cuisine: str = "pan_indian"


class RecipeRequest(BaseModel):
    """One dish, for which the reader has asked to see actual steps."""

    user_id: Optional[str] = None
    dish_name: str = Field(min_length=1, max_length=120)
    ingredients: list[str] = Field(default_factory=list, max_length=30)
    portions_g: dict[str, float] = Field(default_factory=dict)
    cooking_skill: str = "intermediate"
    regional_cuisine: str = "pan_indian"


@router.post("/recipe")
async def meal_recipe(
    request: RecipeRequest,
    auth_id: str = Depends(current_user_id),
) -> dict:
    """
    Cooking steps for a single dish, generated when the reader asks for them.

    Meal plans used to ship a `recipe_steps` placeholder -- "Prepare the listed
    ingredients and cook to taste", or three lines of generic advice about
    using less oil. That is not a recipe, and presenting it as one in the slot
    labelled "recipe" is worse than leaving the slot empty.

    Real steps are not generated with the week because they would cost more
    tokens than everything else in the plan combined, and the provider budget
    is the binding constraint on whether a plan gets generated at all (see the
    arithmetic in llm_service). One dish on request is affordable; thirty-five
    dishes up front are not.
    """
    owner = assert_can_access(request.user_id, auth_id)
    return await generate_recipe_steps(
        dish_name=request.dish_name,
        ingredients=request.ingredients,
        portions_g=request.portions_g,
        cooking_skill=request.cooking_skill,
        regional_cuisine=request.regional_cuisine,
        exclusions=exclusions_for_user(owner),
    )


@router.post("/swap-meal")
async def swap_meal_slot(
    request: SwapMealRequest,
    auth_id: str = Depends(current_user_id),
) -> dict:
    """
    Returns 3 tailored alternative Indian dishes matching calories, protein, and dietary preferences.
    """
    owner = assert_can_access(request.user_id, auth_id)
    _, prefs = saved_profiles(owner)
    diet = prefs.dietary_preference.value if prefs else (request.dietary_preference or "vegetarian")
    alternatives = find_meal_swaps(
        current_dish_name=request.current_dish_name,
        meal_slot=request.meal_slot,
        target_calories=request.target_calories,
        dietary_preference=diet,
        regional_cuisine=prefs.regional_cuisine if prefs else request.regional_cuisine,
        exclusions=exclusions_for_user(owner, request.day_name, diet_override=diet),
    )
    return {
        "day_name": request.day_name,
        "meal_slot": request.meal_slot,
        "current_dish": request.current_dish_name,
        "alternatives": alternatives,
    }
