"""
routers/metabolic_router.py
===========================
API endpoints for Precision Metabolic Intelligence:
1. Postprandial Glucose Curve Simulation & Meal Sequencing
2. Gut Microbiome Plant Biodiversity Score (30 Plants/Week)
3. South Asian Cardiometabolic Risk Stratification
4. Instant Culturally-Tailored Meal Swaps
"""
from __future__ import annotations

from typing import Any, Optional
from fastapi import APIRouter, Depends, HTTPException

from backend.deps import assert_can_access, current_user_id
from pydantic import BaseModel, Field

from backend.services.metabolic_service import (
    analyze_gut_plant_diversity,
    calculate_cardiometabolic_risk,
    find_meal_swaps,
    simulate_glucose_curve,
)
from backend.services.storage_service import storage

router = APIRouter(dependencies=[Depends(current_user_id)])


class GlucoseSimulationRequest(BaseModel):
    carbs_g: float = Field(..., ge=0, description="Total carbohydrates in grams")
    fiber_g: float = Field(default=5.0, ge=0, description="Dietary fiber in grams")
    protein_g: float = Field(default=15.0, ge=0, description="Protein in grams")
    fat_g: float = Field(default=10.0, ge=0, description="Healthy fat in grams")
    fasting_glucose_mg_dl: float = Field(default=92.0, ge=50, le=300, description="Fasting blood glucose")
    has_diabetes: bool = False
    has_prediabetes: bool = False


class RiskAssessmentRequest(BaseModel):
    user_id: Optional[str] = None
    age: int = Field(default=30, ge=5, le=120)
    gender: str = "male"
    bmi: float = Field(..., ge=10, le=70)
    activity_level: str = "sedentary"
    diseases: list[str] = Field(default_factory=list)
    biomarkers: dict[str, Optional[float]] = Field(default_factory=dict)


class MealSwapRequest(BaseModel):
    current_dish_name: str
    meal_slot: str
    target_calories: float = Field(default=400, ge=50)
    dietary_preference: str = "vegetarian"
    regional_cuisine: str = "pan_indian"


@router.post("/simulate-glucose")
async def simulate_glucose_endpoint(request: GlucoseSimulationRequest) -> dict[str, Any]:
    """
    Returns 180-minute comparative blood glucose curves:
    Standard Meal vs. Sequenced Meal (Fiber first -> Protein -> Carbs).
    """
    return simulate_glucose_curve(
        carbs_g=request.carbs_g,
        fiber_g=request.fiber_g,
        protein_g=request.protein_g,
        fat_g=request.fat_g,
        fasting_glucose_mg_dl=request.fasting_glucose_mg_dl,
        has_diabetes=request.has_diabetes,
        has_prediabetes=request.has_prediabetes,
    )


@router.get("/gut-diversity/{user_id}")
async def gut_diversity_endpoint(
    user_id: str,
    auth_id: str = Depends(current_user_id),
) -> dict[str, Any]:
    """
    Calculates weekly unique plant biodiversity score across planned meals and adherence logs.
    Target: 30 distinct plant foods per week.
    """
    user_id = assert_can_access(user_id, auth_id)
    profile = storage.get_profile(user_id) or {}
    adherence = storage.list_records("adherence_logs", user_id)

    collected_ingredients: list[str] = []

    # 1. From saved 7-day meal plan
    meal_plan = profile.get("meal_plan") or {}
    for day in meal_plan.get("week", []):
        for slot in ("breakfast", "mid_morning_snack", "lunch", "evening_snack", "dinner"):
            meal = day.get(slot, {})
            collected_ingredients.extend(meal.get("ingredients", []))

    # 2. From logged meals
    for log in adherence:
        if log.get("meal_name"):
            collected_ingredients.append(log["meal_name"])

    # Nothing planned or logged means nothing to score. A fixed list of 14
    # "baseline" plants used to be scored here and shown as the user's own.
    if not collected_ingredients:
        return {
            "status": "not_assessed",
            "unique_plants_count": None,
            "target_count": 30,
            "message": "Plan or log some meals to see how many different plant foods you eat in a week.",
        }

    result = analyze_gut_plant_diversity(collected_ingredients)
    result["status"] = "assessed"
    result["source"] = "meal plan and meal log" if adherence else "meal plan (planned, not eaten)"
    return result


@router.post("/risk-assessment")
async def risk_assessment_endpoint(request: RiskAssessmentRequest) -> dict[str, Any]:
    """
    Evaluates South Asian Cardiometabolic Risk Index incorporating Asian-Indian BMI,
    glycemic markers, and lipid ratios.
    """
    return calculate_cardiometabolic_risk(
        bmi=request.bmi,
        age=request.age,
        gender=request.gender,
        activity_level=request.activity_level,
        diseases=request.diseases,
        biomarkers=request.biomarkers,
    )


@router.post("/swap-dish")
async def swap_dish_endpoint(
    request: MealSwapRequest,
    auth_id: str = Depends(current_user_id),
) -> dict[str, Any]:
    """
    Returns 3 tailored alternative Indian dishes matching calories, protein, and dietary preferences.
    Screened against the caller's saved allergies, diet and conditions.
    """
    from backend.services.user_exclusions import exclusions_for_user

    alternatives = find_meal_swaps(
        current_dish_name=request.current_dish_name,
        meal_slot=request.meal_slot,
        target_calories=request.target_calories,
        dietary_preference=request.dietary_preference,
        regional_cuisine=request.regional_cuisine,
        exclusions=exclusions_for_user(auth_id, diet_override=request.dietary_preference),
    )
    return {
        "current_dish": request.current_dish_name,
        "slot": request.meal_slot,
        "alternatives_count": len(alternatives),
        "alternatives": alternatives,
    }
